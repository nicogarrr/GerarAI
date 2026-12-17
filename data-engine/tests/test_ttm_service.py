"""TTM desde la base de datos y derivación YTD en la ingesta SEC (AAPL).

Mismas cifras reales que tests/test_ttm_fundamentals.py (fixture
tests/fixtures/aapl_ttm.json). Sin red: el companyfacts es un dict mínimo con
el formato real de la SEC.
"""

from __future__ import annotations

import json
from datetime import UTC
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.entities import Base, Company, Document, FinancialFact
from app.services.ttm_service import build_company_ttm

M = 1_000_000


class _Fixture:
    """Cifras reales de Apple: tests/fixtures/aapl_ttm.json (ver «_fuente»)."""

    def __init__(self, data: dict) -> None:
        self.__dict__.update(data)


aapl = _Fixture(json.loads((Path(__file__).parent / "fixtures" / "aapl_ttm.json").read_text("utf-8")))


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    with factory() as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db, ticker="AAPL"):
    company = Company(
        ticker=ticker, name=ticker, exchange="NASDAQ", currency="USD",
        sector="S", industry="I", company_type="quality",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _fact(db, company, metric, period, value, quarter, *, source="SEC", reported=True,
          unit="USD", source_id=None):
    db.add(FinancialFact(
        company_id=company.id, metric=metric, value=Decimal(str(value)), unit=unit,
        period=period, fiscal_year=int(period[:4]) if quarter == "FY" else None,
        fiscal_quarter=quarter, source_type=source, is_reported=reported,
        source_id=source_id,
    ))


def _seed_revenue(db, company):
    # Trimestres de 3 meses (10-Q) y FY25 (10-K) de Apple, en millones.
    labels = ["Q1", "Q2", "Q3", "Q1", "Q2", "Q3"]
    for (_, end, val), label in zip(aapl.REVENUE_Q, labels, strict=True):
        _fact(db, company, "revenue", f"{end}:{label}", val, label)
    for _, end, val in aapl.REVENUE_FY:
        _fact(db, company, "revenue", f"{end}:FY", val, "FY")


def _metric(payload, name):
    return next(m for m in payload["metrics"] if m["metric"] == name)


def test_endpoint_ttm_ventas_y_balance_aapl(db):
    """Ventas TTM = 102.466 (Q4 FY25 = FY − 9M) + 143.756 + 111.184 + 109.417
    = 466.823; caja = último trimestre (27/06/2026) = 39.544."""
    company = _company(db)
    _seed_revenue(db, company)
    for (end, val), label in zip(aapl.CASH_Q, ["Q1", "Q2", "Q3", "Q1", "Q2", "Q3"], strict=True):
        _fact(db, company, "cash_and_equivalents", f"{end}:{label}", val, label)
    _fact(db, company, "cash_and_equivalents", f"{aapl.FY25_END}:FY", 35_934, "FY")
    db.commit()

    payload = build_company_ttm(db, company)
    revenue = _metric(payload, "revenue")
    assert revenue["value"] == Decimal("466823")
    assert revenue["basis"] == "TTM"
    assert revenue["label"] == "TTM (últimos 4 trimestres)"
    assert revenue["provenance"] == "INFERIDO"
    assert [q["origin"] for q in revenue["quarters"]] == ["FY-9M", "10-Q", "10-Q", "10-Q"]
    cash = _metric(payload, "cash_and_equivalents")
    assert cash["value"] == Decimal("39544")
    assert cash["basis"] == "Q"
    assert payload["as_of"].isoformat() == aapl.Q3_FY26
    assert _metric(payload, "net_income")["basis"] == "SIN_DATOS"


def test_fuente_oficial_gana_a_fmp_en_el_mismo_periodo(db):
    """Mismo trimestre en SEC y en FMP: gana SEC (SOURCE_PRIORITY)."""
    company = _company(db)
    _seed_revenue(db, company)
    _fact(db, company, "revenue", f"{aapl.Q3_FY26}:Q3", 1, "Q3", source="FMP")
    db.commit()
    assert _metric(build_company_ttm(db, company), "revenue")["value"] == Decimal("466823")


def test_segmento_no_entra_en_el_consolidado(db):
    company = _company(db)
    _seed_revenue(db, company)
    doc = Document(
        company_id=company.id, source_type="SEC", title="Segmento",
        source_url="https://example.com/segmento", metadata_={"segment": "iphone"},
    )
    db.add(doc)
    db.flush()
    _fact(db, company, "revenue", f"{aapl.Q3_FY26}:Q3", 5, "Q3", source="SEC", source_id=doc.id)
    db.commit()
    assert _metric(build_company_ttm(db, company), "revenue")["value"] == Decimal("466823")


def test_solo_anual_cae_a_fy_etiquetado(db):
    company = _company(db)
    _fact(db, company, "revenue", f"{aapl.FY25_END}:FY", 416_161, "FY")
    db.commit()
    revenue = _metric(build_company_ttm(db, company), "revenue")
    assert revenue["basis"] == "FY"
    assert revenue["label"] == "FY (último ejercicio)"
    assert revenue["value"] == Decimal("416161")


def test_stale_asts_operating_income_not_current(db):
    company = _company(db, ticker="ASTS")
    _fact(db, company, "revenue", "2026-06-30:FY", 115300000, "FY")
    _fact(db, company, "operating_income", "2021-03-31:FY", -2370000, "FY")
    db.commit()
    payload = build_company_ttm(db, company)
    old = _metric(payload, "operating_income")
    assert old["value"] is None
    assert old["basis"] == "SIN_DATOS"
    assert "2021-03-31" in old["note"]
    assert "2026-06-30" in old["note"]
    assert _metric(payload, "revenue")["value"] == Decimal("115300000")


def test_recent_annual_fallback_remains_available(db):
    company = _company(db)
    _fact(db, company, "revenue", "2026-06-30:FY", 100, "FY")
    _fact(db, company, "operating_income", "2025-12-31:FY", 20, "FY")
    db.commit()
    assert _metric(build_company_ttm(db, company), "operating_income")["value"] == Decimal("20")


def _seed_capex_over_ocf(db, company):
    """Cuatro trimestres consecutivos con capex > flujo operativo (capex en
    negativo, salida de caja): OCF 12.000 M, capex -15.500 M por trimestre."""
    quarters = [("2025-03-31", "Q1"), ("2025-06-30", "Q2"), ("2025-09-30", "Q3"), ("2025-12-31", "Q4")]
    for end, label in quarters:
        _fact(db, company, "operating_cash_flow", f"{end}:{label}", 12_000 * M, label)
        _fact(db, company, "capital_expenditure", f"{end}:{label}", -15_500 * M, label)


def test_fcf_negativo_por_capex_va_con_nota_explicada(db):
    company = _company(db, "CAPX")
    _seed_capex_over_ocf(db, company)
    db.commit()
    payload = build_company_ttm(db, company)
    fcf = next(m for m in payload["metrics"] if m["metric"] == "free_cash_flow")
    assert Decimal(str(fcf["value"])) == Decimal(4 * -3_500 * M)  # TTM: 4 trimestres de -3.500 M
    assert fcf["note"] is not None
    assert "capex" in fcf["note"].lower()
    assert "supera" in fcf["note"]
    assert "flujo de caja operativo" in fcf["note"]


def test_fcf_positivo_sin_nota_de_capex(db):
    company = _company(db, "CAPY")
    quarters = [("2025-03-31", "Q1"), ("2025-06-30", "Q2"), ("2025-09-30", "Q3"), ("2025-12-31", "Q4")]
    for end, label in quarters:
        _fact(db, company, "operating_cash_flow", f"{end}:{label}", 20_000 * M, label)
        _fact(db, company, "capital_expenditure", f"{end}:{label}", -15_500 * M, label)
    db.commit()
    payload = build_company_ttm(db, company)
    fcf = next(m for m in payload["metrics"] if m["metric"] == "free_cash_flow")
    assert Decimal(str(fcf["value"])) == Decimal(4 * 4_500 * M)  # TTM: 4 trimestres de 4.500 M
    assert fcf["note"] is None


def test_ocf_negativo_nota_distinta_del_capex(db):
    company = _company(db, "CAPZ")
    quarters = [("2025-03-31", "Q1"), ("2025-06-30", "Q2"), ("2025-09-30", "Q3"), ("2025-12-31", "Q4")]
    for end, label in quarters:
        _fact(db, company, "operating_cash_flow", f"{end}:{label}", -2_000 * M, label)
        _fact(db, company, "capital_expenditure", f"{end}:{label}", -15_500 * M, label)
    db.commit()
    payload = build_company_ttm(db, company)
    fcf = next(m for m in payload["metrics"] if m["metric"] == "free_cash_flow")
    assert fcf["note"] is not None
    assert "ya es negativo" in fcf["note"]


_CAPEX_GENERIC = "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&ticker=CAPS&type=10-K"
_CAPEX_ACCESSION = "0000001234-25-000001"
_CAPEX_EXACT = "https://www.sec.gov/Archives/edgar/data/1234/000000123425000001/0000001234-25-000001-index.htm"


def _capex_doc(db, company, *, url=_CAPEX_GENERIC, source="SEC", published=None):
    document = Document(
        company_id=company.id, title="Synthetic filing source", source_type=source,
        source_url=url, published_at=published, metadata_={"provider": source, "normalized": True},
    )
    db.add(document)
    db.flush()
    return document


def _capex_input(db, company, end, quarter, amount, document, *, source="SEC",
                 filed=None, accession=_CAPEX_ACCESSION, reported=True, unit="EUR"):
    db.add(FinancialFact(
        company_id=company.id, metric="capital_expenditure", value=Decimal(amount),
        period=f"{end.isoformat()}:{quarter}", fiscal_quarter=quarter, source_type=source,
        unit=unit, is_reported=reported, source_id=document.id if document else None,
        accession_number=accession, filed=filed,
    ))


def _capex_response(db, company):
    from app.schemas.ttm import CompanyTtmOut

    db.commit()
    response = CompanyTtmOut.model_validate(build_company_ttm(db, company)).model_dump(mode="json")
    return _metric(response, "capital_expenditure")


@pytest.mark.parametrize(
    ("case", "expected"), [
        ("linked", ["SEC"]), ("direct_filing", ["SEC"]), ("unlinked", None),
        ("missing_date", None), ("before_period", None), ("future", None), ("no_accession", None),
        ("wrong_host", None), ("another_filing", None), ("wrong_doc_date", None),
        ("wrong_company", None), ("wrong_doc_origin", None), ("vendor", None),
        ("wrong_wrapper_ticker", None), ("duplicate_wrapper_ticker", None),
        ("alternate_wrapper_cik", None), ("missing_wrapper_query", None),
        ("merged_esef", None), ("synthesized_zero", None),
    ],
)
def test_capex_zero_requires_traceable_filing_and_remains_zero(db, case, expected):
    from datetime import date, datetime, timedelta

    company = _company(db, "CAPS")
    company.cik = "1234"
    end = date(2024, 12, 31)
    filed = date(2025, 2, 10)
    document = _capex_doc(
        db, _company(db, "OTHER") if case == "wrong_company" else company,
        source="ESEF" if case in {"wrong_doc_origin", "merged_esef"} else "SEC",
        url={
            "direct_filing": _CAPEX_EXACT,
            "wrong_doc_date": _CAPEX_EXACT,
            "another_filing": _CAPEX_EXACT.replace("000001", "000002"),
            "wrong_host": _CAPEX_GENERIC.replace("www.sec.gov", "www.sec.gov@fixture.invalid"),
            "merged_esef": None,
            "wrong_wrapper_ticker": _CAPEX_GENERIC.replace("ticker=CAPS", "ticker=OTHER"),
            "duplicate_wrapper_ticker": _CAPEX_GENERIC + "&ticker=OTHER",
            "alternate_wrapper_cik": _CAPEX_GENERIC.replace("ticker=CAPS", "CIK=9876"),
            "missing_wrapper_query": _CAPEX_GENERIC.split("?")[0],
        }.get(case, _CAPEX_GENERIC),
        published=datetime(2025, 2, 11 if case == "wrong_doc_date" else 10, tzinfo=UTC),
    )
    date_override = {"missing_date": None, "before_period": end - timedelta(days=1), "future": date.today() + timedelta(days=1)}
    source = {"vendor": "FMP", "merged_esef": "ESEF"}.get(case, "SEC")
    _capex_input(db, company, end, "FY", 0, None if case == "unlinked" else document,
                 filed=date_override.get(case, filed), accession=None if case == "no_accession" else _CAPEX_ACCESSION,
                 source=source, reported=case != "synthesized_zero")
    capex = _capex_response(db, company)
    assert capex["capex_filing_sources"] == expected
    assert Decimal(capex["value"]) == 0
    assert (capex["unit"], capex["basis"], capex["period_end"]) == ("EUR", "FY", end.isoformat())


@pytest.mark.parametrize("case", ["linked", "vendor", "stored_positive", "derived_positive", "mixed_unit"])
def test_capex_certification_preserves_ttm_and_checks_derived_quarter_sign(db, case):
    from datetime import date, timedelta

    company = _company(db, "CAPS")
    company.cik = "1234"
    document = _capex_doc(db, company)
    ends = [date(2024, 3, 31), date(2024, 6, 30), date(2024, 9, 30), date(2024, 12, 31),
            date(2025, 3, 31), date(2025, 6, 30), date(2025, 9, 30)]
    labels = ["Q1", "Q2", "Q3", "FY", "Q1", "Q2", "Q3"]
    for i, (end, label) in enumerate(zip(ends, labels, strict=True)):
        amount = (-200 if case == "derived_positive" else -360) if label == "FY" else -90
        _capex_input(db, company, end, label, 10 if i == 6 and case == "stored_positive" else amount, document,
                     filed=end + timedelta(days=45), source="FMP" if i == 6 and case == "vendor" else "SEC",
                     unit="USD" if i == 6 and case == "mixed_unit" else "EUR")
    capex = _capex_response(db, company)
    assert capex["capex_filing_sources"] == (["SEC"] if case in {"linked", "mixed_unit"} else None)
    if case == "mixed_unit":
        assert capex["basis"] == "FY" and Decimal(capex["value"]) == -360 and not capex["quarters"]
    else:
        assert (capex["unit"], capex["basis"], capex["provenance"]) == ("EUR", "TTM", "INFERIDO")
        assert len(capex["fact_ids"]) == 7 and len(capex["quarters"]) == 4
        q4 = capex["quarters"][0]
        assert q4["origin"] == "FY-9M" and not q4["reported"]
        assert Decimal(q4["value"]) == (70 if case == "derived_positive" else -90)
        assert Decimal(capex["value"]) == {"derived_positive": -200, "stored_positive": -260}.get(case, -360)


def test_deuda_fechada_en_el_futuro_no_es_el_ultimo_balance(db):
    """Un hecho de deuda/caja con cierre (o presentación) posterior a hoy es
    ingesta incoherente: no desplaza al último balance real ni fecha la
    deuda neta en el futuro."""
    from datetime import date, timedelta

    company = _company(db, "FUTD")
    today = date.today()
    past = today - timedelta(days=90)
    future = today + timedelta(days=365)
    for metric, value in (("total_debt", 100), ("cash_and_equivalents", 40)):
        _fact(db, company, metric, f"{past.isoformat()}:Q3", value, "Q3")
        _fact(db, company, metric, f"{future.isoformat()}:FY", value * 10, "FY")
    db.commit()
    payload = build_company_ttm(db, company)
    debt = _metric(payload, "total_debt")
    assert debt["value"] == Decimal("100")
    assert debt["period_end"] == past
    net = _metric(payload, "net_debt")
    assert net["value"] == Decimal("60") and net["period_end"] == past
    assert payload["as_of"] is None or payload["as_of"] <= today
