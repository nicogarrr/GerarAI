"""Contraste EDGAR vs Yahoo en fundamentales clave (sin red).

Hueco: la ingesta Yahoo descartaba los pares (metrica, ejercicio) con
hecho oficial, asi que para un emisor SEC nunca habia segundo testigo del
mismo periodo e ingresos/beneficio jamas se contrastaban. Con el flag
EDGAR_YAHOO_CONTRAST_ENABLED el testigo se graba en el metadata del
documento Yahoo (nunca como hecho) y la discrepancia sale «en revisión»
con la cifra oficial mandando, sin promediar.
"""

from datetime import date
from decimal import Decimal

import pandas as pd
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.models.entities import Base, Company, Document, FinancialFact
from app.services.edgar_contrast import compare_metric, contrast, contrast_for_company
from app.services.yahoo_fundamentals_service import refresh_gaps_from_yahoo


def _off(value, period="2025-12-31:FY", unit="USD"):
    return {"metric": "revenue", "value": value, "unit": unit, "period": period,
            "filed": "2026-02-01", "accession_number": "0000000000-26-000001"}


def _wit(value, period="2025-12-31:FY", unit="USD"):
    return {"metric": "revenue", "value": value, "unit": unit, "period": period,
            "retrieved_at": "2026-12-12T00:00:00+00:00", "symbol": "ACME"}


def test_acuerdo_dentro_de_tolerancia_confirma():
    out = compare_metric("revenue", _off(100e9), _wit(100.5e9))
    assert out["status"] == "confirmado"
    assert out["chosen"]["value"] == 100e9


def test_discrepancia_en_revision_sin_promediar():
    out = compare_metric("revenue", _off(100e9), _wit(80e9))
    assert out["status"] == "en_revision"
    assert out["chosen"]["value"] == 100e9  # manda EDGAR, no (100+80)/2
    assert out["witness"]["value"] == 80e9
    assert "en revisión" in out["note"] and "sin promediar" in out["note"]
    assert out["chosen"]["accession_number"] and out["witness"]["retrieved_at"]


def test_error_de_escala_se_senala():
    out = compare_metric("revenue", _off(100e9), _wit(100e6))
    assert out["status"] == "en_revision"
    assert "escala" in out["note"]


def test_signo_distinto_en_beneficio_es_revision():
    off = {**_off(2e9), "metric": "net_income"}
    wit = {**_wit(-2e9), "metric": "net_income"}
    out = compare_metric("net_income", off, wit)
    assert out["status"] == "en_revision" and "signo" in out["note"]


def test_periodos_o_divisas_distintos_no_se_comparan():
    assert compare_metric("revenue", _off(100e9), _wit(100e9, period="2024-12-31:FY"))["status"] == "sin_contraste"
    assert compare_metric("revenue", _off(100e9), _wit(100e9, unit="EUR"))["status"] == "no_comparable"


def test_sin_testigo_o_sin_oficial_queda_etiquetado():
    assert compare_metric("revenue", _off(100e9), None)["status"] == "sin_contraste"
    out = compare_metric("revenue", None, _wit(100e9))
    assert out["status"] == "una_sola_fuente_no_oficial" and out["chosen"] is None


def test_contraste_completo_resume_en_revision():
    out = contrast([_off(100e9)], [_wit(50e9)])
    assert out["status"] == "en_revision" and out["en_revision"] == ["revenue"]


# -- integracion: testigo en metadata, nunca como hecho ---------------------


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    with factory() as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db):
    c = Company(
        ticker="ACME", name="Acme Corporation", exchange="NASDAQ", currency="USD",
        sector="S", industry="I", company_type="research_candidate",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(c)
    db.commit()
    return c


def _sec_fact(db, company, metric, value, unit="USD"):
    doc = db.scalars(select(Document).where(
        Document.company_id == company.id, Document.source_type == "SEC")).first()
    if doc is None:
        doc = Document(company_id=company.id, title="10-K ACME", source_type="SEC",
                       source_url="https://www.sec.gov/Archives/edgar/data/1/000000000026000001/acme.htm")
        db.add(doc)
        db.flush()
    db.add(FinancialFact(
        company_id=company.id, metric=metric, value=Decimal(str(value)), unit=unit,
        period="2025-12-31:FY", fiscal_year=2025, fiscal_quarter="FY",
        source_id=doc.id, source_type="SEC", is_reported=True,
        confidence=Decimal("0.95"), filed=date(2026, 2, 1),
        accession_number="0000000000-26-000001",
    ))
    db.commit()


def _yahoo_fetcher(revenue=80e9):
    col = pd.Timestamp("2025-12-31")
    income = pd.DataFrame(
        {col: [revenue, 10e9, 1e9]},
        index=["Total Revenue", "Net Income", "Diluted Average Shares"],
    )
    balance = pd.DataFrame(
        {col: [5e9, 2e9, 3e9]},
        index=["Total Debt", "Cash And Cash Equivalents", "Net Debt"],
    )
    return lambda symbol: {
        "name": "Acme Corporation", "currency": "USD",
        "income": income, "balance": balance, "cashflow": pd.DataFrame(),
    }


def _seed_official(db, company):
    _sec_fact(db, company, "revenue", 100e9)
    _sec_fact(db, company, "net_income", 10e9)
    _sec_fact(db, company, "total_debt", 5e9)
    _sec_fact(db, company, "cash_and_equivalents", 2e9)
    _sec_fact(db, company, "shares_diluted", 1e9, unit="shares")


def test_flag_encendido_graba_testigo_y_marca_revision_sin_tocar_hechos(db):
    company = _company(db)
    _seed_official(db, company)
    out = refresh_gaps_from_yahoo(db, company, fetcher=_yahoo_fetcher(), contrast_enabled=True)
    # Todo ya era oficial: no importa hechos Yahoo, pero el testigo queda.
    assert out["facts_imported"] == 0
    yahoo_facts = db.scalars(select(FinancialFact).where(
        FinancialFact.source_type == "YAHOO_FUNDAMENTALS")).all()
    assert yahoo_facts == []
    doc = db.get(Document, out["source_document_id"])
    witness = {r["metric"]: r for r in doc.metadata_["contrast_witness"]}
    assert witness["revenue"]["value"] == 80e9 and witness["revenue"]["retrieved_at"]
    block = out["contrast"]
    assert block["status"] == "en_revision" and block["en_revision"] == ["revenue"]
    rev = block["metrics"]["revenue"]
    assert rev["chosen"]["value"] == 100e9 and rev["chosen"]["filed"] == "2026-02-01"
    assert rev["chosen"]["accession_number"] == "0000000000-26-000001"
    assert block["metrics"]["net_income"]["status"] == "confirmado"
    # La lectura pura posterior reproduce el mismo veredicto.
    assert contrast_for_company(db, company)["en_revision"] == ["revenue"]


def test_flag_apagado_no_graba_testigo_y_mantiene_el_rechazo(db):
    company = _company(db)
    _seed_official(db, company)
    with pytest.raises(RuntimeError, match="nada que complementar"):
        refresh_gaps_from_yahoo(db, company, fetcher=_yahoo_fetcher(), contrast_enabled=False)
    docs = db.scalars(select(Document).where(
        Document.source_type == "YAHOO_FUNDAMENTALS")).all()
    assert all("contrast_witness" not in (d.metadata_ or {}) for d in docs)
