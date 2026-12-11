"""GET /api/companies/{ticker}/splits y POST .../splits/refresh.

Los splits persistidos (`CorporateAction`, misma fuente que usa el ajuste
por splits de PER y TTM) no tenían lectura por empresa: solo el sync de
cartera (`POST /corporate-actions/splits/sync`) y el listado de
`/corporate-actions`. Sin filas, 200 con recorrido vacío (nunca un split
inventado); las filas de otro tenant no se cruzan; ticker desconocido,
404. El refresh contra el proveedor no se prueba aquí (red): el servicio
(`SplitIngestionService.sync_company`) ya lo cubre
`test_split_ingestion.py`; de la ruta solo se prueba el 404.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import uuid4

from fastapi.testclient import TestClient

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import Company, CorporateAction, Tenant
from tests.auth_helpers import auth_settings, signed_request

SECRET = "company-splits-route-test-secret"


def _client(monkeypatch) -> tuple[TestClient, str, str]:
    monkeypatch.setattr(
        auth_module,
        "get_settings",
        lambda: auth_settings(strict=True, secret=SECRET),
    )
    init_db()
    tenant_ext = f"company-splits-{uuid4().hex[:8]}"
    db = SessionLocal()
    db.add(Tenant(external_id=tenant_ext, name="Company splits route test"))
    db.commit()
    db.close()
    return TestClient(main.app), tenant_ext, "company-splits-user"


def _tenant_id(external_id: str) -> int:
    db = SessionLocal()
    try:
        return db.query(Tenant).filter(Tenant.external_id == external_id).one().id
    finally:
        db.close()


def _company(db, ticker: str) -> Company:
    company = Company(
        ticker=ticker,
        name="Company splits route test co",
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


def _split(db, company: Company, action_type: str, day: date, ratio: str) -> None:
    db.add(
        CorporateAction(
            company_id=company.id,
            action_type=action_type,
            effective_date=day,
            ratio=Decimal(ratio),
            description="",
            applied=False,
            source="yahoo",
        )
    )


def test_splits_lists_registered_splits_in_date_order(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)
    ticker = f"SPL{uuid4().hex[:5].upper()}"
    db = SessionLocal()
    db.info["tenant_id"] = _tenant_id(tenant)
    company = _company(db, ticker)
    _split(db, company, "split", date(2024, 6, 7), "10")
    _split(db, company, "split", date(2020, 8, 28), "4")
    _split(db, company, "reverse_split", date(2015, 1, 2), "0.1")
    _split(db, company, "ticker_change", date(2023, 1, 1), "1")
    db.commit()
    db.close()

    res = signed_request(
        client, SECRET, tenant, user, "GET", f"/api/companies/{ticker}/splits"
    )

    assert res.status_code == 200, res.text
    payload = res.json()
    assert payload["ticker"] == ticker
    assert payload["count"] == 3
    assert [e["effective_date"] for e in payload["events"]] == [
        "2015-01-02",
        "2020-08-28",
        "2024-06-07",
    ]
    assert [e["ratio"] for e in payload["events"]] == [0.1, 4.0, 10.0]
    assert [e["action_type"] for e in payload["events"]] == [
        "reverse_split",
        "split",
        "split",
    ]
    assert payload["events"][2]["source"] == "yahoo"
    assert payload["source"] == "corporate_actions"


def test_splits_unknown_ticker_is_404(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)

    res = signed_request(
        client, SECRET, tenant, user, "GET", "/api/companies/NOEXISTE123/splits"
    )

    assert res.status_code == 404, res.text


def test_splits_empty_company_returns_zero(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)
    ticker = f"SPL{uuid4().hex[:5].upper()}"
    db = SessionLocal()
    db.info["tenant_id"] = _tenant_id(tenant)
    _company(db, ticker)
    db.commit()
    db.close()

    res = signed_request(
        client, SECRET, tenant, user, "GET", f"/api/companies/{ticker}/splits"
    )

    assert res.status_code == 200, res.text
    assert res.json()["count"] == 0
    assert res.json()["events"] == []


def test_splits_do_not_leak_across_tenants(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)
    ticker = f"SPL{uuid4().hex[:5].upper()}"
    db = SessionLocal()
    db.info["tenant_id"] = _tenant_id(tenant)
    company = _company(db, ticker)
    db.commit()
    db.close()

    other_ext = f"company-splits-other-{uuid4().hex[:8]}"
    db = SessionLocal()
    db.add(Tenant(external_id=other_ext, name="Company splits other tenant"))
    db.commit()
    db.info["tenant_id"] = _tenant_id(other_ext)
    _split(db, company, "split", date(2024, 6, 7), "10")
    db.commit()
    db.close()

    res = signed_request(
        client, SECRET, tenant, user, "GET", f"/api/companies/{ticker}/splits"
    )

    assert res.status_code == 200, res.text
    assert res.json()["count"] == 0


def test_splits_refresh_unknown_ticker_is_404(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)

    res = signed_request(
        client,
        SECRET,
        tenant,
        user,
        "POST",
        "/api/companies/NOEXISTE123/splits/refresh",
    )

    assert res.status_code == 404, res.text
