"""Role-gate owner-only en las credenciales de broker (PUT/DELETE/POST ibkr).

Mismo criterio que las claves LLM: solo el propietario del espacio toca las
credenciales de IBKR; cualquier otro usuario firmado del mismo tenant
recibe 403 y la denegación queda auditada.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import main
from app.core import auth as auth_module
from app.core import database as database_module
from app.core.config import get_settings
from app.core.database import SessionLocal, init_db
from app.models.entities import AuditLog, Tenant
from tests.auth_helpers import auth_settings, signed_request

SECRET = "ibkr-gate-test-secret-with-at-least-32-characters"


@pytest.fixture()
def client(monkeypatch) -> TestClient:
    init_db()
    monkeypatch.setattr(
        auth_module,
        "get_settings",
        lambda: auth_settings(strict=True, secret=SECRET, app_env="local", required=True),
    )
    monkeypatch.setattr(
        database_module,
        "settings",
        database_module.settings.model_copy(update={"research_auth_required": True}),
    )
    monkeypatch.setenv("LLM_SETTINGS_ENCRYPTION_KEY", "y" * 40)
    get_settings.cache_clear()
    return TestClient(main.app)


def _tenant_con_owner(client: TestClient) -> str:
    tenant = f"ibkr-gate-{uuid4().hex[:8]}"
    # El primer usuario materializa el tenant y queda como owner.
    response = signed_request(client, SECRET, tenant, "owner-user", "GET", "/api/settings/ibkr")
    assert response.status_code == 200
    return tenant


def _denegaciones(tenant: str) -> int:
    with SessionLocal() as db:
        row = db.execute(select(Tenant).where(Tenant.external_id == tenant)).scalar_one()
        return len(
            list(
                db.execute(
                    select(AuditLog)
                    .where(AuditLog.tenant_id == row.id)
                    .where(AuditLog.action == "settings.llm.update_denied")
                ).scalars()
            )
        )


def test_miembro_no_puede_conectar_borrar_ni_sincronizar_ibkr(client: TestClient) -> None:
    tenant = _tenant_con_owner(client)
    put = signed_request(
        client,
        SECRET,
        tenant,
        "other-user",
        "PUT",
        "/api/settings/ibkr",
        json_body={"token": "tok", "query_id": "123", "account_id": "U12345"},
    )
    assert put.status_code == 403
    delete = signed_request(client, SECRET, tenant, "other-user", "DELETE", "/api/settings/ibkr")
    assert delete.status_code == 403
    sync = signed_request(client, SECRET, tenant, "other-user", "POST", "/api/settings/ibkr/sync")
    assert sync.status_code == 403
    assert _denegaciones(tenant) == 3


def test_owner_pasa_el_gate(client: TestClient, monkeypatch) -> None:
    from app.services import ibkr_connection_service as ibkr

    tenant = _tenant_con_owner(client)

    monkeypatch.setattr(ibkr, "disconnect", lambda db: {"connected": False})
    delete = signed_request(client, SECRET, tenant, "owner-user", "DELETE", "/api/settings/ibkr")
    assert delete.status_code == 200

    # PUT: el gate deja pasar y falla despues, en la descarga del broker (sin
    # red en tests): 422 de ConnectionError, nunca 403.
    async def boom(token, query_id):
        raise ibkr.ConnectionError("sin red en tests")

    monkeypatch.setattr(ibkr, "download", boom)
    put = signed_request(
        client,
        SECRET,
        tenant,
        "owner-user",
        "PUT",
        "/api/settings/ibkr",
        json_body={"token": "tok-valido", "query_id": "123456", "account_id": "U12345"},
    )
    assert put.status_code == 422
    assert put.status_code != 403
