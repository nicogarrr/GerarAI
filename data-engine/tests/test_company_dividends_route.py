"""GET /api/companies/{ticker}/dividends: historial por empresa y tenant.

Solo ``dividend_records`` ya ingeridas. Una empresa sin filas devuelve 200 con
recorrido vacio (nunca importes inventados); las filas de otro tenant no se
cruzan. La frecuencia solo se publica cuando el historial cubre 12 meses.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from fastapi.testclient import TestClient

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.core.local_date import local_today
from app.models import Company, DividendRecord, Tenant
from app.schemas.api import CompanyDividendsOut
from tests.auth_helpers import auth_settings, signed_request

SECRET = "company-dividends-route-test-sec"


def _client(monkeypatch) -> tuple[TestClient, str, str]:
    monkeypatch.setattr(
        auth_module,
        "get_settings",
        lambda: auth_settings(strict=True, secret=SECRET),
    )
    init_db()
    tenant_ext = f"company-dividends-{uuid4().hex[:8]}"
    db = SessionLocal()
    db.add(Tenant(external_id=tenant_ext, name="Company dividends route test"))
    db.commit()
    db.close()
    return TestClient(main.app), tenant_ext, "company-dividends-user"


def _tenant_id(external_id: str) -> int:
    db = SessionLocal()
    try:
        return db.query(Tenant).filter(Tenant.external_id == external_id).one().id
    finally:
        db.close()


def _company(db, ticker: str) -> Company:
    company = Company(
        ticker=ticker,
        name="Company dividends route test co",
        exchange="NASDAQ",
        currency="USD",
        sector="T",
        industry="T",
        company_type="stock",
        valuation_model="dcf",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.flush()
    return company


def test_dividends_history_uses_tenant_records_and_frequency(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)
    ticker = f"DVD{uuid4().hex[:5].upper()}"
    today = local_today()
    db = SessionLocal()
    db.info["tenant_id"] = _tenant_id(tenant)
    company = _company(db, ticker)
    # Una fila fuera de los ultimos 12 meses certifica cobertura; las cuatro
    # de dentro permiten inferir una frecuencia trimestral.
    for days, amount in ((370, "0.20"), (300, "0.25"), (210, "0.25"), (120, "0.25"), (30, "0.30")):
        db.add(
            DividendRecord(
                company_id=company.id,
                ex_date=today - timedelta(days=days),
                pay_date=today - timedelta(days=days - 15),
                amount=Decimal(amount),
                currency="USD",
                source="fmp",
                fetched_at=datetime(2026, 11, 20, 12, tzinfo=UTC),
            )
        )
    db.commit()
    db.close()

    res = signed_request(
        client, SECRET, tenant, user, "GET", f"/api/companies/{ticker}/dividends"
    )

    assert res.status_code == 200, res.text
    payload = res.json()
    CompanyDividendsOut.model_validate(payload)
    assert payload["ticker"] == ticker
    assert payload["company_name"] == "Company dividends route test co"
    assert payload["as_of"] == today.isoformat()
    assert payload["count"] == 5
    assert [row["ex_date"] for row in payload["records"]] == sorted(
        (row["ex_date"] for row in payload["records"]), reverse=True
    )
    newest = payload["records"][0]
    assert newest["ex_date"] == (today - timedelta(days=30)).isoformat()
    assert newest["amount"] == 0.3
    assert newest["currency"] == "USD"
    assert newest["source"] == "fmp"
    assert newest["pay_date"] == (today - timedelta(days=15)).isoformat()
    assert payload["frequency_per_year"] == 4
    assert payload["frequency_basis"] == "trailing_12m"
    assert payload["last_fetched_at"].startswith("2026-11-20T12:00:00")
    assert payload["uncertain"] == []


def test_dividends_empty_company_is_200_without_inventing_rows(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)
    ticker = f"DVD{uuid4().hex[:5].upper()}"
    db = SessionLocal()
    db.info["tenant_id"] = _tenant_id(tenant)
    _company(db, ticker)
    db.commit()
    db.close()

    res = signed_request(
        client, SECRET, tenant, user, "GET", f"/api/companies/{ticker}/dividends"
    )

    assert res.status_code == 200, res.text
    payload = res.json()
    CompanyDividendsOut.model_validate(payload)
    assert payload["count"] == 0
    assert payload["records"] == []
    assert payload["uncertain"] == []
    assert payload["frequency_per_year"] is None
    assert payload["frequency_basis"] == "no_records"
    assert payload["last_fetched_at"] is None


def test_public_dividend_records_are_shared_across_tenants(monkeypatch) -> None:
    """Los dividendos DECLARADOS por el proveedor son datos públicos.

    La cartera, la caja y el ledger de dividendos cobrados siguen siendo
    privados; `DividendRecord` solo guarda la declaración de la empresa.
    """
    client, tenant_a, user = _client(monkeypatch)
    tenant_b = f"company-dividends-{uuid4().hex[:8]}"
    db = SessionLocal()
    db.add(Tenant(external_id=tenant_b, name="Company dividends other tenant"))
    db.commit()
    tenant_b_id = db.query(Tenant).filter(Tenant.external_id == tenant_b).one().id
    db.info["tenant_id"] = _tenant_id(tenant_a)
    ticker = f"DVD{uuid4().hex[:5].upper()}"
    company = _company(db, ticker)
    company_id = company.id
    db.commit()
    db.close()

    other = SessionLocal()
    other.info["tenant_id"] = tenant_b_id
    other.add(
        DividendRecord(
            company_id=company_id,
            ex_date=local_today() - timedelta(days=30),
            amount=Decimal("1.0"),
            currency="USD",
            source="fmp",
        )
    )
    other.commit()
    other.close()

    mine = signed_request(
        client, SECRET, tenant_a, user, "GET", f"/api/companies/{ticker}/dividends"
    )
    theirs = signed_request(
        client, SECRET, tenant_b, user, "GET", f"/api/companies/{ticker}/dividends"
    )

    assert mine.status_code == 200, mine.text
    assert mine.json()["count"] == 1
    assert theirs.status_code == 200, theirs.text
    assert theirs.json()["count"] == 1


def test_dividends_unknown_ticker_is_404(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)

    res = signed_request(
        client,
        SECRET,
        tenant,
        user,
        "GET",
        f"/api/companies/NOEXISTE{uuid4().hex[:5].upper()}/dividends",
    )

    assert res.status_code == 404
