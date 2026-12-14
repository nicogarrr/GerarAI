"""Margenes anuales y cambio en puntos: mismo cierre, ejercicio anterior consecutivo."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace as NS
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import Company, Document, FinancialFact, Tenant
from app.models.entities import Base
from app.services.margin_trend_service import build_margin_trend
from tests.auth_helpers import auth_settings, signed_request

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
    period,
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


def two_years(setup):
    fact(setup, "revenue", 1000, "2024-12-31:FY")
    fact(setup, "operating_income", 200, "2024-12-31:FY")
    fact(setup, "revenue", 1200, "2025-12-31:FY", filed=date(2026, 2, 1))
    fact(setup, "operating_income", 300, "2025-12-31:FY")
    fact(setup, "gross_profit", 600, "2025-12-31:FY")
    fact(setup, "net_income", 90, "2025-12-31:FY")


def test_margins_and_change_in_points(setup):
    db, company, _ = setup
    two_years(setup)
    out = build_margin_trend(db, company, TODAY)
    assert out["status"] == "DERIVADO" and out["unit_change"] == "pp"
    latest, prior = out["series"]
    assert latest["date"] == "2025-12-31" and latest["prior_date"] == "2024-12-31"
    op = latest["margins"]["operating_margin"]
    assert op["pct"] == 25 and op["prior_pct"] == 20 and op["change_pp"] == 5
    assert op["change_status"] == "DERIVADO"
    assert op["evidence"]["revenue"]["reported_on"] == "2026-02-01"
    assert op["evidence"]["operating_income"]["source_url"] == "https://www.sec.gov/test"
    gm = latest["margins"]["gross_margin"]
    assert gm["pct"] == 50 and gm["prior_pct"] is None and gm["change_pp"] is None
    assert gm["change_status"] == "SIN_DATOS"
    assert latest["margins"]["net_margin"]["pct"] == pytest.approx(7.5)
    assert prior["prior_date"] is None and prior["margins"]["operating_margin"]["change_pp"] is None
    assert prior["margins"]["net_margin"]["status"] == "SIN_DATOS"
    assert prior["margins"]["net_margin"]["evidence"] is None


def test_gap_year_is_not_compared(setup):
    db, company, _ = setup
    fact(setup, "revenue", 1000, "2023-12-31:FY")
    fact(setup, "operating_income", 200, "2023-12-31:FY")
    fact(setup, "revenue", 1200, "2025-12-31:FY")
    fact(setup, "operating_income", 300, "2025-12-31:FY")
    latest = build_margin_trend(db, company, TODAY)["series"][0]
    assert latest["prior_date"] is None
    assert latest["margins"]["operating_margin"]["change_pp"] is None


def test_window_edges_350_and_380(setup):
    db, company, _ = setup
    fact(setup, "revenue", 100, "2025-12-31:FY")
    fact(setup, "revenue", 100, "2025-01-16:FY")  # 349 dias antes: fuera
    s = {x["date"]: x["prior_date"] for x in build_margin_trend(db, company, TODAY)["series"]}
    assert s["2025-12-31"] is None
    fact(setup, "revenue", 100, "2025-01-15:FY")  # 350 dias: dentro
    s = {x["date"]: x["prior_date"] for x in build_margin_trend(db, company, TODAY)["series"]}
    assert s["2025-12-31"] == "2025-01-15"


def test_window_upper_edge(setup):
    db, company, _ = setup
    fact(setup, "revenue", 100, "2025-12-31:FY")
    fact(setup, "revenue", 100, "2024-12-16:FY")  # 380 dias: dentro
    assert build_margin_trend(db, company, TODAY)["series"][0]["prior_date"] == "2024-12-16"


def test_window_over_380_excluded(setup):
    db, company, _ = setup
    fact(setup, "revenue", 100, "2025-12-31:FY")
    fact(setup, "revenue", 100, "2024-12-15:FY")  # 381 dias: fuera
    assert build_margin_trend(db, company, TODAY)["series"][0]["prior_date"] is None


def test_revenue_not_positive_gives_no_margin(setup):
    db, company, _ = setup
    fact(setup, "revenue", 0, "2025-12-31:FY")
    fact(setup, "operating_income", 5, "2025-12-31:FY")
    m = build_margin_trend(db, company, TODAY)["series"][0]["margins"]["operating_margin"]
    assert m["pct"] is None and m["status"] == "SIN_DATOS"


def test_close_without_revenue_is_not_listed(setup):
    db, company, _ = setup
    fact(setup, "operating_income", 5, "2025-12-31:FY")
    out = build_margin_trend(db, company, TODAY)
    assert out["series"] == [] and out["status"] == "SIN_DATOS"


def test_default_today_and_closes_limit(setup):
    db, company, _ = setup
    for year in range(2018, 2026):
        fact(setup, "revenue", 100, f"{year}-12-31:FY")
    out = build_margin_trend(db, company)
    assert out["as_of"] == date.today().isoformat()
    assert [s["date"][:4] for s in out["series"]] == ["2025", "2024", "2023", "2022", "2021"]
    assert len(build_margin_trend(db, company, TODAY, closes=2)["series"]) == 2


def test_latest_fact_wins_for_same_close(setup):
    db, company, _ = setup
    fact(setup, "revenue", 100, "2025-12-31:FY")
    fact(setup, "revenue", 200, "2025-12-31:FY")
    fact(setup, "operating_income", 20, "2025-12-31:FY")
    assert build_margin_trend(db, company, TODAY)["series"][0]["margins"]["operating_margin"]["pct"] == 10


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
def test_untrusted_revenue_is_ignored(setup, kw):
    db, company, _ = setup
    kw.setdefault("period", "2025-12-31:FY")
    fact(setup, "revenue", 100, **kw)
    assert build_margin_trend(db, company, TODAY)["series"] == []


def test_fiscal_year_ending_today_is_included(setup):
    db, company, _ = setup
    fact(setup, "revenue", 100, "2026-12-07:FY")
    assert build_margin_trend(db, company, TODAY)["series"][0]["date"] == "2026-12-07"


@pytest.mark.parametrize("url", ["http://x.test/a", "", None, "https://", "http://[bad"])
def test_source_without_https_is_ignored(setup, url):
    db, company, _ = setup
    bad = Document(company_id=company.id, title="x", source_type="SEC", source_url=url)
    db.add(bad)
    db.flush()
    fact(setup, "revenue", 100, "2025-12-31:FY", doc=bad)
    assert build_margin_trend(db, company, TODAY)["series"] == []


def test_fact_without_document_is_ignored(setup):
    db, company, _ = setup
    row = fact(setup, "revenue", 100, "2025-12-31:FY")
    row.source_id = None
    db.flush()
    db.expire_all()
    assert build_margin_trend(db, company, TODAY)["series"] == []


def test_non_finite_value_is_ignored():
    doc = NS(source_url="https://www.sec.gov/x")
    row = NS(
        metric="revenue",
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
    assert build_margin_trend(db, NS(id=1, ticker="T"), TODAY)["series"] == []


SECRET = "margin-trend-route-test-secret-32-chars!!"


def test_route_200_and_404(monkeypatch):
    monkeypatch.setattr(auth_module, "get_settings", lambda: auth_settings(strict=True, secret=SECRET))
    init_db()
    ext, ticker = f"mt-{uuid4().hex[:8]}", f"ZM{uuid4().hex[:5]}".upper()
    db = SessionLocal()
    db.add(Tenant(external_id=ext, name="mt"))
    db.add(
        Company(
            ticker=ticker,
            name="MT",
            exchange="NYSE",
            currency="USD",
            company_type="operating",
            valuation_model="unassigned",
        )
    )
    db.commit()
    db.close()
    client = TestClient(main.app)
    ok = signed_request(client, SECRET, ext, "u", "GET", f"/api/companies/{ticker}/margin-trend")
    assert ok.status_code == 200, ok.text
    assert ok.json()["status"] == "SIN_DATOS"
    miss = signed_request(client, SECRET, ext, "u", "GET", "/api/companies/NOEXISTE9/margin-trend")
    assert miss.status_code == 404


def _company_row():
    db = SessionLocal()
    ticker = f"ZE{uuid4().hex[:5]}".upper()
    db.add(
        Company(
            ticker=ticker,
            name="E",
            exchange="NYSE",
            currency="USD",
            company_type="operating",
            valuation_model="unassigned",
        )
    )
    db.commit()
    db.close()
    return ticker


def _seed(ticker, tenant_ext, revenue):
    db = SessionLocal()
    tenant = db.query(Tenant).filter_by(external_id=tenant_ext).one()
    company = db.query(Company).filter_by(ticker=ticker).one()
    doc = Document(
        company_id=company.id,
        tenant_id=tenant.id,
        title="10-K",
        source_type="SEC",
        source_url="https://www.sec.gov/x",
        published_at=datetime(2026, 2, 1, tzinfo=UTC),
    )
    db.add(doc)
    db.flush()
    for metric, value in (("revenue", revenue), ("operating_income", 10)):
        db.add(
            FinancialFact(
                company_id=company.id,
                tenant_id=tenant.id,
                source_id=doc.id,
                source_type="SEC",
                metric=metric,
                value=Decimal(value),
                unit="USD",
                period="2025-12-31:FY",
                fiscal_quarter="FY",
                is_reported=True,
            )
        )
    db.commit()
    db.close()


def test_two_companies_and_two_tenants_do_not_mix(monkeypatch):
    monkeypatch.setattr(auth_module, "get_settings", lambda: auth_settings(strict=True, secret=SECRET))
    init_db()
    ext_a, ext_b = f"mt-{uuid4().hex[:8]}", f"mt-{uuid4().hex[:8]}"
    db = SessionLocal()
    db.add_all([Tenant(external_id=ext_a, name="a"), Tenant(external_id=ext_b, name="b")])
    db.commit()
    db.close()
    t1, t2 = _company_row(), _company_row()
    _seed(t1, ext_a, 100)
    _seed(t2, ext_a, 200)
    client = TestClient(main.app)

    def get(ext, ticker):
        return signed_request(client, SECRET, ext, "u", "GET", f"/api/companies/{ticker}/margin-trend").json()

    assert get(ext_a, t1)["series"][0]["margins"]["operating_margin"]["pct"] == 10
    assert get(ext_a, t2)["series"][0]["margins"]["operating_margin"]["pct"] == 5
    assert get(ext_b, t1)["status"] == "SIN_DATOS"


def _prior_of(setup, *dates):
    db, company, _ = setup
    fact(setup, "revenue", 100, "2025-12-31:FY")
    for d in dates:
        fact(setup, "revenue", 100, f"{d}:FY")
    return {x["date"]: x["prior_date"] for x in build_margin_trend(db, company, TODAY)["series"]}[
        "2025-12-31"
    ]


def test_two_closes_in_window_pick_closest_to_one_year(setup):
    assert _prior_of(setup, "2025-01-15", "2024-12-31", "2024-12-17") == "2024-12-31"


def test_prior_pick_does_not_depend_on_insertion_order(setup):
    assert _prior_of(setup, "2025-01-15", "2024-12-17") == "2024-12-17"  # 350 (a 15 dias) vs 379 (a 14)


def test_equal_distance_prefers_the_more_recent_close(setup):
    assert _prior_of(setup, "2024-12-21", "2025-01-06") == "2025-01-06"  # 375 y 355 a 10 dias


def test_note_declares_net_income_is_attributable(setup):
    db, company, _ = setup
    two_years(setup)
    assert "atribuible" in build_margin_trend(db, company, TODAY)["note"]


def test_tie_between_360_and_370_days_picks_the_more_recent(setup):
    # 2025-12-31 menos 360 dias = 2025-01-05; menos 370 = 2024-12-26: ambos a 5 dias de un ano.
    assert _prior_of(setup, "2024-12-26", "2025-01-05") == "2025-01-05"


def test_tie_between_360_and_370_days_reverse_insertion_order(setup):
    assert _prior_of(setup, "2025-01-05", "2024-12-26") == "2025-01-05"


def test_gross_margin_outside_100_is_sin_datos(setup):
    db, company, _doc = setup
    fact(setup, "revenue", 100, "2025-12-31:FY")
    fact(setup, "gross_profit", -779, "2025-12-31:FY")
    fact(setup, "operating_income", 10, "2025-12-31:FY")
    db.commit()
    out = build_margin_trend(db, company, today=TODAY)
    margins = out["series"][0]["margins"]
    assert margins["gross_margin"]["pct"] is None
    assert margins["gross_margin"]["status"] == "SIN_DATOS"
    assert margins["operating_margin"]["pct"] is None
