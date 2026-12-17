"""Clases de acciones y CUSIP/13F: el separador no es la identidad.

El master nombra las clases con punto (BRK.B, BF.B, HEI.A) y el seed de
FinanceDatabase con guion (BRK-B, BF-B, HEI-A). El cruce exacto por
ticker dejaba esas empresas sin CUSIP verificado y el panel 13F decia
«sin identificador» para tenencias que existen; y si las dos clases
compartian CUSIP por un dato malo, las tenencias de una se atribuian a
la otra. Aqui se prueba la regla general, no un parche por ticker:
misma clase con otro separador casa, la clase contraria nunca, y un
CUSIP compartido entre clases hermanas es conflicto (fail-closed).
"""

from __future__ import annotations

import importlib.util
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import _scope_tenant_queries
from app.models import Company, FundManager, ManagerHolding
from app.models.entities import Base, InstrumentReference
from app.services.institutional_holders import universe_cusips
from app.services.instrument_reference import (
    get_by_ticker,
    normalize_row,
    normalize_ticker,
    reference_ticker_candidates,
)
from app.services.investor_overlap import _cusip, cusips_for_companies, holders_by_ticker

AS_OF = date(2026, 10, 1)
SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "backfill_company_isin.py"

# Identificadores reales por clase (ISIN -> CUSIP es su nucleo US).
CLASSES = [
    # ticker master, ticker seed, ISIN, CUSIP
    ("BRK.A", "BRK-A", "US0846701086", "084670108"),
    ("BRK.B", "BRK-B", "US0846707026", "084670702"),
    ("BF.A", "BF-A", "US1156371007", "115637100"),
    ("BF.B", "BF-B", "US1156372096", "115637209"),
    ("HEI", "HEI", "US4228061093", "422806109"),
    ("HEI.A", "HEI-A", "US4228062083", "422806208"),
    ("GOOGL", "GOOGL", "US02079K3059", "02079K305"),
    ("GOOG", "GOOG", "US02079K1079", "02079K107"),
]


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    # Como en test_backfill_company_isin_script: las consultas de este
    # test son explicitas, sin el scoping automatico por tenant.
    event.remove(Session, "do_orm_execute", _scope_tenant_queries)
    try:
        with Session(engine) as session:
            yield session
    finally:
        event.listen(Session, "do_orm_execute", _scope_tenant_queries)
        engine.dispose()


def _company(ticker: str, isin: str | None = None) -> Company:
    return Company(
        ticker=ticker, name=f"{ticker} Inc", exchange="NYSE", currency="USD",
        sector="T", industry="T", company_type="stock", valuation_model="dcf",
        special_sources=[], special_risks=[], factor_tags=[], isin=isin,
    )


def _seed_classes(db: Session, *, cusip_in_reference: bool = True) -> list[Company]:
    companies = [_company(master) for master, _seed, _isin, _cusip in CLASSES]
    db.add_all(companies)
    db.add_all([
        InstrumentReference(
            ticker_normalized=seed, isin=isin,
            cusip=cusip if cusip_in_reference else None,
            name=f"{master} reference", exchange="NYQ",
            as_of=AS_OF, source="financedatabase",
        )
        for master, seed, isin, cusip in CLASSES
    ])
    db.commit()
    return companies


def test_normalize_ticker_canonicaliza_separador_sin_tocar_la_clase():
    assert normalize_ticker("BRK-B") == "BRK.B"
    assert normalize_ticker("brk/b") == "BRK.B"
    assert normalize_ticker("BRK.A") == "BRK.A"
    assert normalize_ticker("SAN.MC") == "SAN.MC"
    assert normalize_ticker("NOVO-B.CO") == "NOVO-B.CO"
    assert reference_ticker_candidates("BRK.B") == ["BRK.B", "BRK-B", "BRK/B"]
    row = normalize_row({"symbol": "BF-B", "isin": "US1156372096"}, as_of=AS_OF)
    assert row is not None and row["ticker_normalized"] == "BF.B"


def test_cada_clase_resuelve_su_propio_cusip_desde_el_seed_con_guion(db):
    companies = _seed_classes(db)
    resolved = cusips_for_companies(db, companies)
    for master, _seed, _isin, cusip in CLASSES:
        assert resolved[master][0] == cusip, master
    # Y el universo 13F incluye ambas clases, cada una con su empresa.
    universe = universe_cusips(db)
    assert universe["084670108"].ticker == "BRK.A"
    assert universe["084670702"].ticker == "BRK.B"
    assert universe["115637209"].ticker == "BF.B"
    assert universe["02079K107"].ticker == "GOOG"


def test_cusip_se_deriva_del_isin_de_referencia_sin_cusip(db):
    companies = _seed_classes(db, cusip_in_reference=False)
    resolved = cusips_for_companies(db, companies)
    assert resolved["BRK.B"][0] == "084670702"
    assert resolved["BRK.A"][0] == "084670108"


def test_la_clase_contraria_nunca_es_alias(db):
    company = _company("BRK.B")
    reference = InstrumentReference(
        ticker_normalized="BRK-A", isin="US0846701086", cusip="084670108",
        as_of=AS_OF, source="financedatabase",
    )
    cusip, reason = _cusip(company, reference)
    assert cusip is None and "conflicto" in reason
    # Sin referencia de la clase B no hay identidad, aunque exista la A.
    db.add_all([company, reference])
    db.commit()
    assert cusips_for_companies(db, [company])["BRK.B"][0] is None
    assert get_by_ticker(db, "BRK.B") is None


def test_cusip_compartido_entre_clases_es_conflicto_no_tenencias(db):
    # Dato malo: ambas clases con el CUSIP/ISIN de la B.
    companies = [_company("BRK.A"), _company("BRK.B")]
    db.add_all(companies)
    db.add_all([
        InstrumentReference(ticker_normalized=seed, isin="US0846707026",
                            cusip="084670702", as_of=AS_OF, source="financedatabase")
        for seed in ("BRK-A", "BRK-B")
    ])
    db.commit()
    resolved = cusips_for_companies(db, companies)
    assert resolved["BRK.A"][0] is None and "comparten" in resolved["BRK.A"][1]
    assert resolved["BRK.B"][0] is None and "comparten" in resolved["BRK.B"][1]
    assert "084670702" not in universe_cusips(db)


def test_ordinaria_y_clase_a_con_mismo_cusip_tambien_conflicto(db):
    companies = [_company("HEI"), _company("HEI.A")]
    db.add_all(companies)
    db.add_all([
        InstrumentReference(ticker_normalized=seed, isin="US4228061093",
                            cusip="422806109", as_of=AS_OF, source="financedatabase")
        for seed in ("HEI", "HEI-A")
    ])
    db.commit()
    resolved = cusips_for_companies(db, companies)
    assert resolved["HEI"][0] is None
    assert resolved["HEI.A"][0] is None


def test_formas_de_la_misma_clase_en_desacuerdo_no_se_eligen_en_silencio(db):
    company = _company("BRK.B")
    db.add_all([
        company,
        InstrumentReference(ticker_normalized="BRK.B", isin="US0846701086",
                            cusip="084670108", as_of=AS_OF, source="otro"),
        InstrumentReference(ticker_normalized="BRK-B", isin="US0846707026",
                            cusip="084670702", as_of=AS_OF, source="financedatabase"),
    ])
    db.commit()
    cusip, reason = cusips_for_companies(db, [company])["BRK.B"]
    assert cusip is None and "conflicto" in reason


def test_holders_13f_de_brk_b_son_los_de_la_clase_b(db):
    companies = _seed_classes(db)
    db.info["tenant_id"] = 1
    manager = FundManager(
        tenant_id=1, cik="0001067983", name="Gestor",
        last_report_date=date(2026, 6, 30), coverage="partial",
    )
    db.add(manager)
    db.flush()
    for cusip, shares in (("084670108", 3), ("084670702", 1_000)):
        db.add(ManagerHolding(
            tenant_id=1, manager_id=manager.id, accession_number="A-1",
            report_date=date(2026, 6, 30), filing_date=date(2026, 8, 14),
            name_of_issuer="BERKSHIRE HATHAWAY INC", title_of_class="COM",
            cusip=cusip, put_call="", value_usd_thousands=Decimal(100),
            shares=Decimal(shares), filing_url="https://www.sec.gov/Archives/example",
        ))
    db.commit()
    assert companies  # el seed deja ambas clases en el universo
    result_b = holders_by_ticker(db, "BRK.B")
    assert result_b is not None and result_b["cusip"] == "084670702"
    assert [h["shares"] for h in result_b["holders"]] == [1000.0]
    result_a = holders_by_ticker(db, "BRK.A")
    assert result_a is not None and result_a["cusip"] == "084670108"
    assert [h["shares"] for h in result_a["holders"]] == [3.0]


def test_backfill_isin_empareja_la_clase_con_guion(db):
    spec = importlib.util.spec_from_file_location("backfill_share_class", SCRIPT)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    db.add_all([_company("BRK.A"), _company("BRK.B"), _company("BF.B")])
    db.add_all([
        InstrumentReference(ticker_normalized=seed, isin=isin, cusip=cusip,
                            as_of=AS_OF, source="financedatabase")
        for _master, seed, isin, cusip in CLASSES
        if seed in ("BRK-A", "BRK-B", "BF-B")
    ])
    db.commit()
    candidates, skipped = script.select_candidates(db)
    by_ticker = {item["ticker"]: item["isin"] for item in candidates}
    assert by_ticker == {
        "BRK.A": "US0846701086",
        "BRK.B": "US0846707026",
        "BF.B": "US1156372096",
    }
    assert skipped == []
