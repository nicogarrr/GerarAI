"""Deuda neta con y sin arrendamientos operativos: mismo cierre, fuente oficial."""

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
from app.services.debt_leases_service import build_debt_leases
from tests.auth_helpers import auth_settings, signed_request

TODAY = date(2026, 12, 7)
CLOSE = "2025-12-31:FY"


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
    period=CLOSE,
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


def test_full_bridge_with_leases(setup):
    db, company, _ = setup
    d = fact(setup, "total_debt", 1000, filed=date(2026, 2, 1))
    fact(setup, "cash_and_equivalents", 300)
    fact(setup, "short_term_investments", 100)
    fact(setup, "operating_lease_liabilities", 250)
    out = build_debt_leases(db, company, TODAY)
    assert out["status"] == "OFICIAL" and out["date"] == "2025-12-31"
    assert out["net_debt_ex_operating_leases"] == 600
    assert out["net_debt_with_operating_leases"] == 850
    assert out["operating_lease_liabilities"] == 250
    assert out["operating_leases_may_be_partial"] is True
    assert "puede ser parcial" in out["note"]
    assert out["short_term_investments_included"] is True
    assert out["parts"]["total_debt"]["fact_id"] == d.id
    assert out["parts"]["total_debt"]["reported_on"] == "2026-02-01"
    assert out["parts"]["total_debt"]["source_url"] == "https://www.sec.gov/test"


def test_no_leases_means_no_with_leases_figure(setup):
    db, company, _ = setup
    fact(setup, "total_debt", 1000)
    fact(setup, "cash_and_equivalents", 300)
    out = build_debt_leases(db, company, TODAY)
    assert out["net_debt_ex_operating_leases"] == 700
    assert out["operating_lease_liabilities"] is None
    assert out["net_debt_with_operating_leases"] is None
    assert out["operating_leases_may_be_partial"] is None
    assert out["short_term_investments_included"] is False
    assert out["parts"]["total_debt"]["reported_on"] is None


def test_cash_from_other_close_is_not_mixed(setup):
    db, company, _ = setup
    fact(setup, "total_debt", 1000, "2025-12-31:FY")
    fact(setup, "cash_and_equivalents", 300, "2024-12-31:FY")
    out = build_debt_leases(db, company, TODAY)
    assert out["status"] == "SIN_DATOS" and out["reason"] == "sin_caja_del_mismo_cierre"
    assert out["date"] == "2025-12-31" and "net_debt_ex_operating_leases" not in out


def test_latest_close_with_debt_is_used(setup):
    db, company, _ = setup
    fact(setup, "total_debt", 1, "2024-12-31:FY")
    fact(setup, "cash_and_equivalents", 0, "2024-12-31:FY")
    fact(setup, "cash_and_equivalents", 5, "2025-12-31:FY")
    out = build_debt_leases(db, company, TODAY)
    assert out["date"] == "2024-12-31" and out["net_debt_ex_operating_leases"] == 1
    # as_of = fecha del cierre, nunca hoy.
    assert out["as_of"] == "2024-12-31"
    assert out["checked_at"] == TODAY.isoformat()


def test_latest_fact_wins_for_same_close(setup):
    db, company, _ = setup
    fact(setup, "total_debt", 1000)
    fact(setup, "total_debt", 900)
    fact(setup, "cash_and_equivalents", 0)
    assert build_debt_leases(db, company, TODAY)["net_debt_ex_operating_leases"] == 900


def test_no_debt_is_sin_datos(setup):
    db, company, _ = setup
    fact(setup, "cash_and_equivalents", 300)
    out = build_debt_leases(db, company)
    assert out["status"] == "SIN_DATOS" and out["reason"] == "sin_deuda_total" and out["date"] is None
    # Sin cierre no hay as-of que afirmar; la lectura sí va fechada.
    assert out["as_of"] is None
    assert out["checked_at"] == date.today().isoformat()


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
def test_untrusted_debt_fact_is_ignored(setup, kw):
    db, company, _ = setup
    fact(setup, "total_debt", 1000, **kw)
    assert build_debt_leases(db, company, TODAY)["reason"] == "sin_deuda_total"


def test_fiscal_year_ending_today_is_included(setup):
    db, company, _ = setup
    fact(setup, "total_debt", 5, "2026-12-07:FY")
    assert build_debt_leases(db, company, TODAY)["date"] == "2026-12-07"


@pytest.mark.parametrize("url", ["http://x.test/a", "", None, "https://", "http://[bad"])
def test_source_without_https_is_ignored(setup, url):
    db, company, _ = setup
    bad = Document(company_id=company.id, title="x", source_type="SEC", source_url=url)
    db.add(bad)
    db.flush()
    fact(setup, "total_debt", 1000, doc=bad)
    assert build_debt_leases(db, company, TODAY)["reason"] == "sin_deuda_total"


def test_fact_without_document_is_ignored(setup):
    db, company, _ = setup
    row = fact(setup, "total_debt", 1000)
    row.source_id = None
    db.flush()
    db.expire_all()
    assert build_debt_leases(db, company, TODAY)["reason"] == "sin_deuda_total"


def test_non_finite_value_is_ignored():
    """SQLite no guarda NaN; Postgres numeric si: se prueba con filas en memoria."""
    doc = NS(source_url="https://www.sec.gov/x")

    def row(metric, value, rid):
        return NS(
            metric=metric,
            value=Decimal(value),
            unit="USD",
            period=CLOSE,
            fiscal_quarter="FY",
            is_reported=True,
            source_type="SEC",
            source=doc,
            id=rid,
            filed=None,
        )

    rows = [row("total_debt", "10", 1), row("cash_and_equivalents", "NaN", 2)]
    db = NS(info={"tenant_id": 1}, scalars=lambda _q: NS(all=lambda: rows))
    out = build_debt_leases(db, NS(id=1, ticker="T"), TODAY)
    assert out["status"] == "SIN_DATOS" and out["reason"] == "sin_caja_del_mismo_cierre"


SECRET = "debt-leases-route-test-secret-32-chars!!"


def test_route_200_and_404(monkeypatch):
    monkeypatch.setattr(auth_module, "get_settings", lambda: auth_settings(strict=True, secret=SECRET))
    init_db()
    ext, ticker = f"dl-{uuid4().hex[:8]}", f"ZD{uuid4().hex[:5]}".upper()
    db = SessionLocal()
    db.add(Tenant(external_id=ext, name="dl"))
    db.add(
        Company(
            ticker=ticker,
            name="DL",
            exchange="NYSE",
            currency="USD",
            company_type="operating",
            valuation_model="unassigned",
        )
    )
    db.commit()
    db.close()
    client = TestClient(main.app)
    ok = signed_request(client, SECRET, ext, "u", "GET", f"/api/companies/{ticker}/debt-leases")
    assert ok.status_code == 200, ok.text
    assert ok.json()["status"] == "SIN_DATOS"
    miss = signed_request(client, SECRET, ext, "u", "GET", "/api/companies/NOEXISTE9/debt-leases")
    assert miss.status_code == 404


def test_newest_close_wins_when_two_have_debt(setup):
    db, company, _ = setup
    for year, debt in (("2024", 10), ("2025", 20)):
        fact(setup, "total_debt", debt, f"{year}-12-31:FY")
        fact(setup, "cash_and_equivalents", 1, f"{year}-12-31:FY")
    out = build_debt_leases(db, company, TODAY)
    assert out["date"] == "2025-12-31" and out["net_debt_ex_operating_leases"] == 19


def _company_row(**kw):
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


def _seed(ticker, tenant_ext, debt):
    from app.models import Tenant as T

    db = SessionLocal()
    tenant = db.query(T).filter_by(external_id=tenant_ext).one()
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
    for metric, value in (("total_debt", debt), ("cash_and_equivalents", 1)):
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
    ext_a, ext_b = f"dl-{uuid4().hex[:8]}", f"dl-{uuid4().hex[:8]}"
    db = SessionLocal()
    db.add_all([Tenant(external_id=ext_a, name="a"), Tenant(external_id=ext_b, name="b")])
    db.commit()
    db.close()
    t1, t2 = _company_row(), _company_row()
    _seed(t1, ext_a, "101")
    _seed(t2, ext_a, "201")
    client = TestClient(main.app)

    def get(ext, ticker):
        return signed_request(client, SECRET, ext, "u", "GET", f"/api/companies/{ticker}/debt-leases").json()

    assert get(ext_a, t1)["net_debt_ex_operating_leases"] == 100
    assert get(ext_a, t2)["net_debt_ex_operating_leases"] == 200
    assert get(ext_b, t1)["status"] == "SIN_DATOS"


def test_latest_quarterly_close_beats_older_fy(setup):
    """A17: el ultimo cierre publicado manda (Q3 10-Q sobre FY anterior),
    con el mismo contrato: mismo cierre/divisa/fuente y period_kind."""
    db, company, _ = setup
    fact(setup, "total_debt", 1000, "2025-12-31:FY")
    fact(setup, "cash_and_equivalents", 300, "2025-12-31:FY")
    fact(setup, "total_debt", 800, "2026-09-30:Q3", quarter="Q3")
    fact(setup, "cash_and_equivalents", 500, "2026-09-30:Q3", quarter="Q3")
    fact(setup, "short_term_investments", 100, "2026-09-30:Q3", quarter="Q3")
    out = build_debt_leases(db, company, TODAY)
    assert out["status"] == "OFICIAL"
    assert out["date"] == "2026-09-30" and out["period_kind"] == "Q3"
    assert out["net_debt_ex_operating_leases"] == 200


def test_incomplete_quarterly_close_does_not_hide_complete_fy(setup):
    """Trimestral a medias (deuda sin caja ingerida): se sirve el FY
    completo y fechado, no SIN_DATOS."""
    db, company, _ = setup
    fact(setup, "total_debt", 1000, "2025-12-31:FY")
    fact(setup, "cash_and_equivalents", 300, "2025-12-31:FY")
    fact(setup, "total_debt", 800, "2026-09-30:Q3", quarter="Q3")
    out = build_debt_leases(db, company, TODAY)
    assert out["status"] == "OFICIAL"
    assert out["date"] == "2025-12-31" and out["period_kind"] == "FY"
    assert out["net_debt_ex_operating_leases"] == 700


def test_fy_wins_over_quarterly_at_same_close_date(setup):
    db, company, _ = setup
    fact(setup, "total_debt", 800, "2025-12-31:Q4", quarter="Q4")
    fact(setup, "cash_and_equivalents", 100, "2025-12-31:Q4", quarter="Q4")
    fact(setup, "total_debt", 1000, "2025-12-31:FY")
    fact(setup, "cash_and_equivalents", 300, "2025-12-31:FY")
    out = build_debt_leases(db, company, TODAY)
    assert out["period_kind"] == "FY"
    assert out["net_debt_ex_operating_leases"] == 700


def test_amendment_wins_over_reingested_original(setup):
    """A22: manda el filed más reciente; reingerir el original (id mayor,
    filed anterior) no resucita la cifra corregida."""
    db, company, _ = setup
    fact(setup, "total_debt", 900, filed=date(2026, 3, 1))   # corrección
    fact(setup, "total_debt", 1000, filed=date(2026, 2, 1))  # original reingerido después
    fact(setup, "cash_and_equivalents", 0, filed=date(2026, 2, 1))
    out = build_debt_leases(db, company, TODAY)
    assert out["net_debt_ex_operating_leases"] == 900
    assert out["parts"]["total_debt"]["reported_on"] == "2026-03-01"


def test_negative_or_future_filed_parts_are_not_official(setup):
    db, company, _ = setup
    fact(setup, "total_debt", -1000)
    fact(setup, "cash_and_equivalents", 300)
    assert build_debt_leases(db, company, TODAY)["reason"] == "sin_deuda_total"
    fact(setup, "total_debt", 1000, filed=date(2027, 1, 1))
    assert build_debt_leases(db, company, TODAY)["reason"] == "sin_deuda_total"
