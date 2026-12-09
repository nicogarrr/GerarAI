"""Partidas no recurrentes etiquetadas: solo FY oficial, con fuente https y fecha."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Company, Document, FinancialFact
from app.models.entities import Base
from app.services import financial_ingestion_service as fis
from app.services.non_recurring_service import build_non_recurring

TODAY = date(2026, 12, 7)


@pytest.fixture
def setup():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.info["tenant_id"] = "tenant-test"
        company = Company(
            ticker="TEST",
            name="Test",
            currency="USD",
            exchange="NASDAQ",
            company_type="operating",
            valuation_model="unassigned",
        )
        db.add(company)
        db.flush()
        doc = Document(
            company_id=company.id,
            title="10-K",
            source_type="SEC",
            source_url="https://www.sec.gov/test",
            published_at=datetime(2026, 2, 1, tzinfo=UTC),
        )
        db.add(doc)
        db.flush()
        yield db, company, doc


def fact(
    setup,
    metric,
    value,
    period="2025-12-31:FY",
    *,
    source_type="SEC",
    unit="USD",
    quarter="FY",
    reported=True,
    doc=None,
    **kw,
):
    db, company, d = setup
    row = FinancialFact(
        company_id=company.id,
        source_id=(doc or d).id,
        source_type=source_type,
        metric=metric,
        value=Decimal(str(value)),
        unit=unit,
        period=period,
        fiscal_quarter=quarter,
        is_reported=reported,
        **kw,
    )
    db.add(row)
    db.flush()
    return row


def test_item_with_pct_and_provenance(setup):
    db, company, _ = setup
    f = fact(setup, "restructuring_charges", 50, filed=date(2026, 2, 1))
    fact(setup, "net_income", 500)
    out = build_non_recurring(db, company, TODAY)
    assert out["status"] == "OFICIAL"
    [item] = out["items"]
    assert item["amount"] == 50 and item["direction"] == "cargo" and item["kind"] == "charge"
    assert item["pct_of_net_income"] == 10 and item["pct_status"] == "DERIVADO"
    assert item["fact_id"] == f.id and item["source_url"] == "https://www.sec.gov/test"
    assert item["reported_on"] == "2026-02-01" and item["date"] == "2025-12-31"
    assert "no significa" in out["coverage_note"]
    assert "USD" in out["coverage_note"] and "SEC, ESEF, CNMV" in out["coverage_note"]


def test_pct_absent_when_net_income_missing_or_not_positive(setup):
    db, company, _ = setup
    fact(setup, "goodwill_impairment", 10, "2024-12-31:FY")
    fact(setup, "goodwill_impairment", 10, "2025-12-31:FY")
    fact(setup, "net_income", -5, "2025-12-31:FY")
    items = {i["date"]: i for i in build_non_recurring(db, company, TODAY)["items"]}
    assert items["2024-12-31"]["pct_of_net_income"] is None
    assert items["2025-12-31"]["pct_of_net_income"] is None
    assert items["2025-12-31"]["pct_status"] == "SIN_DATOS"


def test_zero_amount_has_no_pct(setup):
    db, company, _ = setup
    fact(setup, "asset_impairment", 0)
    fact(setup, "gain_on_sale_business", 0, "2024-12-31:FY")
    fact(setup, "net_income", 100)
    items = build_non_recurring(db, company, TODAY)["items"]
    assert [(i["pct_of_net_income"], i["direction"]) for i in items] == [(None, "nulo")] * 2


def test_net_income_zero_gives_no_pct_and_no_crash(setup):
    db, company, _ = setup
    fact(setup, "restructuring_charges", 5)
    fact(setup, "net_income", 0)
    assert build_non_recurring(db, company, TODAY)["items"][0]["pct_of_net_income"] is None


def test_negative_amount_pct_uses_absolute_value(setup):
    db, company, _ = setup
    fact(setup, "gain_on_sale_business", -20)
    fact(setup, "net_income", 100)
    assert build_non_recurring(db, company, TODAY)["items"][0]["pct_of_net_income"] == 20


def test_fiscal_year_ending_today_is_included_and_non_finite_ignored(setup):
    db, company, _ = setup
    fact(setup, "restructuring_charges", 5, "2026-12-07:FY")
    items = build_non_recurring(db, company, TODAY)["items"]
    assert [i["date"] for i in items] == ["2026-12-07"]


def test_non_finite_value_is_ignored():
    """SQLite no guarda NaN; Postgres numeric si: se prueba con filas en memoria."""
    from types import SimpleNamespace as NS

    doc = NS(source_url="https://www.sec.gov/x")
    row = NS(
        metric="restructuring_charges",
        value=Decimal("NaN"),
        unit="USD",
        period="2025-12-31:FY",
        fiscal_quarter="FY",
        is_reported=True,
        source_type="SEC",
        source=doc,
        id=1,
        filed=None,
    )
    db = NS(info={"tenant_id": 1}, scalars=lambda _q: NS(all=lambda: [row]))
    assert build_non_recurring(db, NS(id=1, ticker="T"), TODAY)["items"] == []


def test_directions(setup):
    db, company, _ = setup
    fact(setup, "gain_on_sale_business", 30, "2025-12-31:FY")
    fact(setup, "gain_on_sale_business", -20, "2024-12-31:FY")
    fact(setup, "asset_impairment", -7, "2023-12-31:FY")
    d = {i["date"]: i["direction"] for i in build_non_recurring(db, company, TODAY)["items"]}
    assert d == {"2025-12-31": "plusvalia", "2024-12-31": "minusvalia", "2023-12-31": "signo_inesperado"}


@pytest.mark.parametrize(
    "kw",
    [
        {"source_type": "seed"},
        {"unit": "shares"},
        {"quarter": "Q1"},
        {"reported": False},
        {"period": "2025-12-31:Q4"},
        {"period": "garbage:FY"},
        {"period": "2027-12-31:FY"},
    ],
)
def test_untrusted_facts_are_ignored(setup, kw):
    db, company, _ = setup
    fact(setup, "restructuring_charges", 50, **kw)
    out = build_non_recurring(db, company, TODAY)
    assert out["items"] == [] and out["status"] == "SIN_DATOS"


@pytest.mark.parametrize("url", ["http://x.test/a", "", None, "https://", "http://[bad"])
def test_source_without_https_is_ignored(setup, url):
    db, company, _ = setup
    bad = Document(company_id=company.id, title="x", source_type="SEC", source_url=url)
    db.add(bad)
    db.flush()
    fact(setup, "restructuring_charges", 50, doc=bad)
    assert build_non_recurring(db, company, TODAY)["items"] == []


def test_fact_without_document_is_ignored(setup):
    db, company, _ = setup
    row = fact(setup, "restructuring_charges", 50)
    row.source_id = None
    db.flush()
    db.expire_all()
    assert build_non_recurring(db, company, TODAY)["items"] == []


def test_years_window_and_order(setup):
    db, company, _ = setup
    fact(setup, "restructuring_charges", 1, "2015-12-31:FY")
    fact(setup, "restructuring_charges", 9, "2016-12-31:FY")
    fact(setup, "restructuring_charges", 2, "2017-12-31:FY")
    fact(setup, "restructuring_charges", 3, "2025-12-31:FY")
    fact(setup, "goodwill_impairment", 4, "2025-12-31:FY")
    items = build_non_recurring(db, company, TODAY)["items"]
    assert [(i["date"], i["metric"]) for i in items] == [
        ("2025-12-31", "restructuring_charges"),
        ("2025-12-31", "goodwill_impairment"),
        ("2017-12-31", "restructuring_charges"),
    ]
    assert len(build_non_recurring(db, company, TODAY, years=2)["items"]) == 2


def test_latest_fact_wins_for_same_period(setup):
    db, company, _ = setup
    fact(setup, "restructuring_charges", 5)
    new = fact(setup, "restructuring_charges", 7)
    [item] = build_non_recurring(db, company, TODAY)["items"]
    assert item["fact_id"] == new.id and item["amount"] == 7


def test_default_today_and_no_reported_filed(setup):
    db, company, _ = setup
    fact(setup, "restructuring_charges", 5, "2024-12-31:FY")
    out = build_non_recurring(db, company, years=100)
    assert out["as_of"] == date.today().isoformat()
    assert out["items"][0]["reported_on"] is None


def test_ingestion_maps_new_concepts_and_version_bumped():
    mapped = {m: cs for m, cs, _u in fis.SEC_METRIC_MAP}
    assert mapped["restructuring_charges"] == ["RestructuringCharges"]
    assert mapped["goodwill_impairment"] == ["GoodwillImpairmentLoss"]
    assert "AssetImpairmentCharges" in mapped["asset_impairment"]
    assert "GainLossOnSaleOfBusiness" in mapped["gain_on_sale_business"]
    assert fis.SEC_INGESTION_RULES_VERSION >= 25
