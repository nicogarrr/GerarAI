"""GET /api/portfolio/twr/rebuild/plan y POST /api/portfolio/twr/rebuild.

La reconstrucción TWR vivía solo como servicio + script
(``TwrRebuildService`` / ``scripts/rebuild_portfolio_twr_snapshots.py``),
sin ruta HTTP: el Historial mostraba Sharpe, caída máxima y días
positivos en N/D (80 instantáneas, 2 observaciones de rentabilidad)
sin ninguna forma de reconstruir la serie desde la UI. Estas rutas
exponen el plan (dry-run, no escribe) y el apply (backup JSON previo +
solo aplica si la reconstrucción está verificada). Servicio real contra
SQLite; los casos de aquí solo ejercitan los retornos tempranos (sin
portfolio / sin operaciones), así que no se escribe ningún snapshot ni
ningún backup.
"""

from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import Portfolio, PortfolioDailySnapshot, Tenant
from tests.auth_helpers import auth_settings, signed_request

SECRET = "portfolio-twr-rebuild-route-test-secret"


def _client(monkeypatch) -> tuple[TestClient, str, str]:
    monkeypatch.setattr(
        auth_module,
        "get_settings",
        lambda: auth_settings(strict=True, secret=SECRET),
    )
    init_db()
    tenant_ext = f"portfolio-twr-rebuild-{uuid4().hex[:8]}"
    db = SessionLocal()
    db.add(Tenant(external_id=tenant_ext, name="Portfolio TWR rebuild test"))
    db.commit()
    db.close()
    return TestClient(main.app), tenant_ext, "portfolio-twr-rebuild-user"


def _snapshot_count(tenant_ext: str) -> int:
    db = SessionLocal()
    tenant_row = db.query(Tenant).filter(Tenant.external_id == tenant_ext).one()
    db.info["tenant_id"] = tenant_row.id
    count = (
        db.query(PortfolioDailySnapshot)
        .join(Portfolio, Portfolio.id == PortfolioDailySnapshot.portfolio_id)
        .filter(Portfolio.tenant_id == tenant_row.id)
        .count()
    )
    db.close()
    return count


def test_twr_rebuild_plan_no_portfolio(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)

    res = signed_request(
        client, SECRET, tenant, user, "GET", "/api/portfolio/twr/rebuild/plan"
    )

    assert res.status_code == 200, res.text
    payload = res.json()
    assert payload["status"] == "no_portfolio"
    assert payload["writes"] == 0


def test_twr_rebuild_plan_accepts_start(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)

    res = signed_request(
        client,
        SECRET,
        tenant,
        user,
        "GET",
        "/api/portfolio/twr/rebuild/plan",
        params={"start": "2026-01-01"},
    )

    assert res.status_code == 200, res.text
    assert res.json()["status"] == "no_portfolio"


def test_twr_rebuild_apply_no_portfolio_does_not_write(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)

    res = signed_request(
        client, SECRET, tenant, user, "POST", "/api/portfolio/twr/rebuild"
    )

    assert res.status_code == 200, res.text
    payload = res.json()
    assert payload["applied"] is False
    assert payload["status"] == "no_portfolio"
    assert _snapshot_count(tenant) == 0


def test_twr_rebuild_empty_portfolio_not_verified(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)
    db = SessionLocal()
    tenant_row = db.query(Tenant).filter(Tenant.external_id == tenant).one()
    db.info["tenant_id"] = tenant_row.id
    db.add(Portfolio(name="Main", base_currency="EUR", is_default=True))
    db.commit()
    db.close()

    plan = signed_request(
        client, SECRET, tenant, user, "GET", "/api/portfolio/twr/rebuild/plan"
    )
    assert plan.status_code == 200, plan.text
    assert plan.json()["status"] == "no_transactions"
    assert "reconstruction_not_verified" in plan.json()["reason"]

    applied = signed_request(
        client, SECRET, tenant, user, "POST", "/api/portfolio/twr/rebuild"
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["applied"] is False
    assert _snapshot_count(tenant) == 0
