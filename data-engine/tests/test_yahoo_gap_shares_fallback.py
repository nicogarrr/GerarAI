"""Modo huecos de Yahoo: acciones del balance cuando no hay media diluida (EBRO, VID).

Medido en vivo el 6-dic-2026: el income_stmt de EBRO.MC y VID.MC no trae
«Diluted Average Shares»; el balance trae «Ordinary Shares Number». La cifra
entra solo en modo huecos, nunca pisa lo oficial y lleva su nota.
"""

from decimal import Decimal

import pandas as pd
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.models.entities import Base, Company, Document, FinancialFact
from app.services.yahoo_fundamentals_service import refresh_from_yahoo, refresh_gaps_from_yahoo
from app.valuation.financial_snapshot import FinancialSnapshotBuilder

COL = pd.Timestamp("2025-12-31")


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    with factory() as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db, ticker="EBRO", name="Ebro Foods, S.A.", exchange="BME", currency="EUR"):
    c = Company(
        ticker=ticker,
        name=name,
        exchange=exchange,
        currency=currency,
        sector="S",
        industry="I",
        company_type="research_candidate",
        valuation_model="unassigned",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    db.add(c)
    db.commit()
    return c


def _fetcher(name="Ebro Foods, S.A.", income_shares=None, balance_shares=153865392.0, currency="EUR"):
    balance_rows = {"Total Debt": 526088000.0}
    if balance_shares is not None:
        balance_rows["Ordinary Shares Number"] = balance_shares
        balance_rows["Share Issued"] = 999.0
    balance = pd.DataFrame({COL: list(balance_rows.values())}, index=list(balance_rows))
    if income_shares is None:
        income = pd.DataFrame({COL: [1.0]}, index=["Total Revenue"])
    else:
        income = pd.DataFrame({COL: [income_shares]}, index=["Diluted Average Shares"])
    return lambda symbol: {
        "name": name,
        "currency": currency,
        "income": income,
        "balance": balance,
        "cashflow": pd.DataFrame(),
    }


def _official(db, company, metric, value, year=2025):
    doc = Document(company_id=company.id, title="d", source_type="ESEF")
    db.add(doc)
    db.flush()
    db.add(
        FinancialFact(
            company_id=company.id,
            metric=metric,
            value=Decimal(str(value)),
            unit="EUR",
            period=f"{year}-12-31:FY",
            fiscal_year=year,
            fiscal_quarter="FY",
            source_id=doc.id,
            source_type="ESEF",
            is_reported=True,
            confidence=Decimal("0.95"),
        )
    )
    db.commit()


def _yahoo_shares(db):
    return db.scalars(
        select(FinancialFact).where(
            FinancialFact.metric == "shares_diluted", FinancialFact.source_type == "YAHOO_FUNDAMENTALS"
        )
    ).all()


def test_sin_media_diluida_usa_acciones_ordinarias_del_balance_con_nota(db):
    company = _company(db)
    out = refresh_gaps_from_yahoo(db, company, fetcher=_fetcher())
    assert out["symbol"] == "EBRO.MC"
    rows = _yahoo_shares(db)
    assert len(rows) == 1
    fact = rows[0]
    assert fact.value == Decimal("153865392") and fact.unit == "shares"
    assert fact.period == "2025-12-31:FY" and fact.fiscal_year == 2025
    assert fact.is_reported is False and fact.confidence == Decimal("0.6")
    doc = db.get(Document, fact.source_id)
    assert doc.metadata_["shares_diluted_fallback"] == (
        "sin media diluida; acciones ordinarias a cierre, Yahoo, una sola fuente"
    )
    assert doc.metadata_["single_source"] is True and doc.metadata_["official"] is False
    assert "shares_diluted" in doc.metadata_["metrics_covered"]


def test_la_cifra_llega_al_snapshot_marcada_como_una_sola_fuente_no_oficial(db):
    company = _company(db)
    _official(db, company, "revenue", 3.14e9)
    _official(db, company, "free_cash_flow", 1.4e8)
    _official(db, company, "cash_and_equivalents", 3.4e8)
    before = FinancialSnapshotBuilder().build(db, company)
    assert "shares_diluted" in before.missing_inputs
    refresh_gaps_from_yahoo(db, company, fetcher=_fetcher())
    snap = FinancialSnapshotBuilder().build(db, company)
    assert "shares_diluted" not in snap.missing_inputs
    assert float(snap.facts["shares_diluted"].value) == pytest.approx(153865392.0)
    provenance = snap.bridge_provenance["shares_diluted"]
    assert provenance["status"] == "single_source"
    assert "una sola fuente, no oficial" in provenance["note"]


def test_con_media_diluida_no_se_usa_el_balance_ni_la_nota(db):
    company = _company(db)
    refresh_gaps_from_yahoo(db, company, fetcher=_fetcher(income_shares=150e6))
    rows = _yahoo_shares(db)
    assert [f.value for f in rows] == [Decimal("150000000")]
    doc = db.get(Document, rows[0].source_id)
    assert "shares_diluted_fallback" not in doc.metadata_


def test_no_pisa_acciones_oficiales_del_mismo_ejercicio(db):
    company = _company(db)
    _official(db, company, "shares_diluted", 154e6)
    refresh_gaps_from_yahoo(db, company, fetcher=_fetcher())
    assert _yahoo_shares(db) == []
    official = db.scalars(select(FinancialFact).where(FinancialFact.source_type == "ESEF")).all()
    assert [f.value for f in official] == [Decimal("154000000")]


def test_sin_acciones_en_ninguna_fila_no_inventa_nada(db):
    company = _company(db)
    refresh_gaps_from_yahoo(db, company, fetcher=_fetcher(balance_shares=None))
    assert _yahoo_shares(db) == []
    doc = db.scalars(select(Document).where(Document.source_type == "YAHOO_FUNDAMENTALS")).one()
    assert "shares_diluted_fallback" not in doc.metadata_
    assert "shares_diluted" not in doc.metadata_["metrics_covered"]


def test_el_mapa_revisado_no_usa_el_respaldo_del_balance(db):
    company = _company(
        db, ticker="KRKNF", name="Kraken Robotics Inc (OTC)", exchange="OTC PINK", currency="USD"
    )
    fetch = _fetcher(name="Kraken Robotics Inc.", currency="CAD")
    refresh_from_yahoo(db, company, fetcher=fetch)
    assert _yahoo_shares(db) == []


def test_acciones_oficiales_no_llevan_etiqueta_de_fuente_no_oficial(db):
    company = _company(db)
    _official(db, company, "revenue", 3.14e9)
    _official(db, company, "free_cash_flow", 1.4e8)
    _official(db, company, "cash_and_equivalents", 3.4e8)
    _official(db, company, "shares_diluted", 154e6)
    snap = FinancialSnapshotBuilder().build(db, company)
    assert snap.facts["shares_diluted"].source_type == "ESEF"
    assert "shares_diluted" not in snap.bridge_provenance


def _fmp(db, company, metric, value, year=2025):
    doc = Document(company_id=company.id, title="d", source_type="FMP")
    db.add(doc)
    db.flush()
    db.add(
        FinancialFact(
            company_id=company.id,
            metric=metric,
            value=Decimal(str(value)),
            unit="shares",
            period=f"{year}-12-31:FY",
            fiscal_year=year,
            fiscal_quarter="FY",
            source_id=doc.id,
            source_type="FMP",
            is_reported=False,
            confidence=Decimal("0.6"),
        )
    )
    db.commit()


def test_la_tesis_no_llama_diluidas_a_las_ordinarias_del_balance(db):
    """R1: la nota «sin media diluida; acciones ordinarias a cierre» llega a la tesis."""
    from app.services.thesis_service import estimated_inputs_markdown

    company = _company(db)
    _official(db, company, "revenue", 3.14e9)
    _official(db, company, "free_cash_flow", 1.4e8)
    _official(db, company, "cash_and_equivalents", 3.4e8)
    refresh_gaps_from_yahoo(db, company, fetcher=_fetcher())
    snap = FinancialSnapshotBuilder().build(db, company)
    provenance = snap.bridge_provenance["shares_diluted"]
    assert provenance["method"] == "acciones ordinarias a cierre (Yahoo)"
    assert "sin media diluida; acciones ordinarias a cierre" in provenance["note"]
    md = estimated_inputs_markdown({"estimated_inputs": [provenance]})
    assert "acciones ordinarias a cierre (Yahoo)" in md
    assert "sin media diluida; acciones ordinarias a cierre" in md


def test_shares_de_fmp_tambien_pasan_por_el_cruce(db):
    """R2: FMP es agregador no oficial: sus acciones van al resolutor, no directas."""
    company = _company(db)
    _official(db, company, "revenue", 3.14e9)
    _official(db, company, "free_cash_flow", 1.4e8)
    _official(db, company, "cash_and_equivalents", 3.4e8)
    _fmp(db, company, "shares_diluted", 35182858)
    snap = FinancialSnapshotBuilder().build(db, company)
    assert snap.facts["shares_diluted"].source_type == "FMP"
    provenance = snap.bridge_provenance["shares_diluted"]
    assert provenance["status"] == "single_source"
    assert "Financial Modeling Prep" in provenance["note"]
    assert provenance["method"] == "acciones diluidas declaradas"
