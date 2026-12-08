"""Role-gate de PUT /settings/llm y audit trail sin secretos.

Solo el propietario del espacio (``tenants.metadata.created_by``) puede
cambiar proveedor/base_url/clave LLM; cualquier otro usuario firmado del
mismo tenant recibe 403 y tanto la denegacion como cada cambio quedan en
``audit_logs`` sin material de clave.
"""

from __future__ import annotations

import json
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

SECRET = "role-gate-test-secret-with-at-least-32-characters"
API_KEY = "sk-role-gate-secret-key-9999"


def _client(monkeypatch) -> TestClient:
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
    return TestClient(main.app)


@pytest.fixture()
def client(monkeypatch) -> TestClient:
    monkeypatch.setenv("LLM_SETTINGS_ENCRYPTION_KEY", "y" * 40)
    get_settings.cache_clear()
    return _client(monkeypatch)


def _payload(**overrides) -> dict:
    payload = {
        "provider": "openai",
        "model": "gpt-4.1-mini",
        "api_key": API_KEY,
        "enabled": True,
    }
    payload.update(overrides)
    return payload


def _tenant_row(external_id: str) -> Tenant:
    with SessionLocal() as db:
        return db.execute(select(Tenant).where(Tenant.external_id == external_id)).scalar_one()


def _audit_rows(tenant_id: int, action: str) -> list[AuditLog]:
    with SessionLocal() as db:
        return list(
            db.execute(
                select(AuditLog).where(AuditLog.tenant_id == tenant_id).where(AuditLog.action == action)
            ).scalars()
        )


def test_member_gets_403_and_denial_is_audited(client: TestClient) -> None:
    tenant = f"rg-member-{uuid4().hex[:8]}"
    # El primer usuario materializa el tenant y queda como owner.
    owner_view = signed_request(client, SECRET, tenant, "owner-user", "GET", "/api/settings/llm")
    assert owner_view.status_code == 200

    denied = signed_request(
        client,
        SECRET,
        tenant,
        "other-user",
        "PUT",
        "/api/settings/llm",
        json_body=_payload(),
    )
    assert denied.status_code == 403
    assert API_KEY not in denied.text

    row = _tenant_row(tenant)
    # Los ajustes no se guardaron: sigue sin clave de tenant.
    still = signed_request(client, SECRET, tenant, "owner-user", "GET", "/api/settings/llm")
    assert still.status_code == 200
    assert still.json()["source"] == "platform"

    denied_events = _audit_rows(row.id, "settings.llm.update_denied")
    assert len(denied_events) == 1
    event = denied_events[0]
    assert event.user_id == "other-user"
    assert (event.after_state or {}).get("reason") == "not_owner"
    assert API_KEY not in json.dumps(event.before_state) + json.dumps(event.after_state)


def test_owner_put_is_audited_without_secret(client: TestClient) -> None:
    tenant = f"rg-owner-{uuid4().hex[:8]}"
    response = signed_request(
        client,
        SECRET,
        tenant,
        "owner-user",
        "PUT",
        "/api/settings/llm",
        json_body=_payload(),
    )
    assert response.status_code == 200, response.text

    row = _tenant_row(tenant)
    events = _audit_rows(row.id, "settings.llm.update")
    assert len(events) == 1
    event = events[0]
    assert event.user_id == "owner-user"
    assert event.resource_type == "tenant_llm_settings"
    before = event.before_state or {}
    after = event.after_state or {}
    assert before.get("source") == "platform"
    assert after.get("source") == "tenant"
    assert after.get("provider") == "openai"
    assert after.get("api_key_configured") is True
    assert after.get("api_key_last4") == "9999"
    # Jamas material de clave en la auditoria.
    blob = json.dumps(before) + json.dumps(after)
    assert API_KEY not in blob
    assert "sk-role-gate" not in blob


def test_legacy_tenant_bootstrap_adopts_first_writer(client: TestClient) -> None:
    external_id = f"rg-legacy-{uuid4().hex[:8]}"
    with SessionLocal() as db:
        db.add(Tenant(external_id=external_id, name="legacy", metadata_={}))
        db.commit()

    adopted = signed_request(
        client,
        SECRET,
        external_id,
        "first-writer",
        "PUT",
        "/api/settings/llm",
        json_body=_payload(),
    )
    assert adopted.status_code == 200, adopted.text

    row = _tenant_row(external_id)
    assert (row.metadata_ or {}).get("created_by") == "first-writer"
    bootstrap = _audit_rows(row.id, "settings.llm.owner_bootstrap")
    assert len(bootstrap) == 1
    assert bootstrap[0].user_id == "first-writer"

    # Una vez adoptado, otro usuario ya no puede escribir ni adoptar.
    denied = signed_request(
        client,
        SECRET,
        external_id,
        "second-writer",
        "PUT",
        "/api/settings/llm",
        json_body=_payload(model="gpt-4.1-nano"),
    )
    assert denied.status_code == 403
    row = _tenant_row(external_id)
    assert (row.metadata_ or {}).get("created_by") == "first-writer"
    assert len(_audit_rows(row.id, "settings.llm.owner_bootstrap")) == 1
