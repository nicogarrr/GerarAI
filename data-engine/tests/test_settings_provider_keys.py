"""BYOK de fuentes de datos: rutas /settings/providers + namespace.

Mismo contrato que el role-gate LLM (#7197): solo el owner guarda/borra,
la clave NUNCA sale en respuestas ni en auditoria (solo last4), el catalogo
es cerrado y guardar NO activa la clave. El namespace de cache/cuota por
tenant+hash(clave) es el aislamiento que exigen las fases de migracion.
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
from app.core.config import Settings, get_settings
from app.core.database import SessionLocal, init_db
from app.models.entities import AuditLog, Tenant
from app.services import tenant_provider_settings_service as provider_svc
from app.services.tenant_provider_settings_service import tenant_key_namespace
from tests.auth_helpers import auth_settings, signed_request

SECRET = "provider-gate-test-secret-with-at-least-32-chars"
API_KEY = "fmp-clave-secreta-tenant-0001"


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


def test_member_recibe_403_y_la_denegacion_queda_auditada(client: TestClient) -> None:
    tenant = f"pg-member-{uuid4().hex[:8]}"
    owner_view = signed_request(client, SECRET, tenant, "owner-user", "GET", "/api/settings/providers")
    assert owner_view.status_code == 200

    denied = signed_request(
        client,
        SECRET,
        tenant,
        "other-user",
        "PUT",
        "/api/settings/providers/fmp",
        json_body={"api_key": API_KEY},
    )
    assert denied.status_code == 403
    assert API_KEY not in denied.text

    row = _tenant_row(tenant)
    events = _audit_rows(row.id, "settings.provider.update_denied")
    assert len(events) == 1
    assert events[0].user_id == "other-user"

    denied_delete = signed_request(
        client, SECRET, tenant, "other-user", "DELETE", "/api/settings/providers/fmp"
    )
    assert denied_delete.status_code == 403

    # No se guardo nada: el owner sigue viendo la fuente sin configurar.
    view = signed_request(client, SECRET, tenant, "owner-user", "GET", "/api/settings/providers")
    fmp = next(p for p in view.json()["providers"] if p["provider_id"] == "fmp")
    assert fmp["api_key_configured"] is False
    assert fmp["api_key_last4"] is None


def test_owner_guarda_y_la_clave_nunca_sale(client: TestClient) -> None:
    tenant = f"pg-owner-{uuid4().hex[:8]}"
    response = signed_request(
        client,
        SECRET,
        tenant,
        "owner-user",
        "PUT",
        "/api/settings/providers/fmp",
        json_body={"api_key": API_KEY},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    # La vista es EXACTAMENTE la publica: nada de sobres cifrados ni campos extra.
    assert set(body) == {
        "provider_id",
        "name",
        "auth_location",
        "license_note",
        "api_key_configured",
        "api_key_last4",
    }
    assert body["api_key_configured"] is True
    assert body["api_key_last4"] == "0001"
    assert body["license_note"] is not None  # FMP: plan gratis solo uso personal
    assert API_KEY not in response.text

    listing = signed_request(client, SECRET, tenant, "owner-user", "GET", "/api/settings/providers")
    assert listing.status_code == 200
    providers = listing.json()["providers"]
    assert len(providers) == 7  # catalogo cerrado completo
    fmp = next(p for p in providers if p["provider_id"] == "fmp")
    assert set(fmp) == {
        "provider_id",
        "name",
        "auth_location",
        "license_note",
        "api_key_configured",
        "api_key_last4",
    }
    assert fmp["api_key_configured"] is True
    assert fmp["api_key_last4"] == "0001"
    assert API_KEY not in listing.text

    row = _tenant_row(tenant)
    events = _audit_rows(row.id, "settings.provider.update")
    assert len(events) == 1
    event = events[0]
    assert event.user_id == "owner-user"
    assert (event.after_state or {}).get("api_key_last4") == "0001"
    blob = json.dumps(event.before_state) + json.dumps(event.after_state)
    assert API_KEY not in blob
    assert "fmp-clave-secreta" not in blob


def test_delete_es_idempotente_y_auditado(client: TestClient) -> None:
    tenant = f"pg-del-{uuid4().hex[:8]}"
    saved = signed_request(
        client,
        SECRET,
        tenant,
        "owner-user",
        "PUT",
        "/api/settings/providers/fred",
        json_body={"api_key": API_KEY},
    )
    assert saved.status_code == 200

    deleted = signed_request(client, SECRET, tenant, "owner-user", "DELETE", "/api/settings/providers/fred")
    assert deleted.status_code == 200
    assert deleted.json()["api_key_configured"] is False
    assert deleted.json()["api_key_last4"] is None

    again = signed_request(client, SECRET, tenant, "owner-user", "DELETE", "/api/settings/providers/fred")
    assert again.status_code == 200
    assert again.json()["api_key_configured"] is False

    row = _tenant_row(tenant)
    events = _audit_rows(row.id, "settings.provider.delete")
    assert len(events) == 1  # solo el primero borro algo
    assert API_KEY not in json.dumps(events[0].before_state) + json.dumps(events[0].after_state)


def test_proveedor_desconocido_es_404_y_clave_vacia_422(client: TestClient) -> None:
    tenant = f"pg-404-{uuid4().hex[:8]}"
    signed_request(client, SECRET, tenant, "owner-user", "GET", "/api/settings/providers")

    unknown_put = signed_request(
        client,
        SECRET,
        tenant,
        "owner-user",
        "PUT",
        "/api/settings/providers/no-existo",
        json_body={"api_key": API_KEY},
    )
    assert unknown_put.status_code == 404
    unknown_delete = signed_request(
        client, SECRET, tenant, "owner-user", "DELETE", "/api/settings/providers/no-existo"
    )
    assert unknown_delete.status_code == 404

    empty = signed_request(
        client,
        SECRET,
        tenant,
        "owner-user",
        "PUT",
        "/api/settings/providers/fmp",
        json_body={"api_key": "   "},
    )
    assert empty.status_code == 422
    assert API_KEY not in empty.text


# ---- Namespace de cache/cuota por tenant+hash(clave) ----


def test_namespace_aisla_tenants_y_claves():
    """El aislamiento exigido antes de aceptar claves de usuario en fuentes."""
    # Misma clave, dos tenants: namespaces distintos (jamaz se sirven datos).
    assert tenant_key_namespace(1, "clave-x") != tenant_key_namespace(2, "clave-x")
    # Mismo tenant, dos claves (rotacion): cuota y cache NO se heredan.
    assert tenant_key_namespace(1, "clave-a") != tenant_key_namespace(1, "clave-b")
    # Estable: mismo tenant y misma clave, mismo namespace.
    assert tenant_key_namespace(1, "clave-x") == tenant_key_namespace(1, "clave-x")
    # Sin clave de usuario: plataforma, igual que hoy.
    assert tenant_key_namespace(None, None) == "platform"
    assert tenant_key_namespace(1, None) == "platform"
    assert tenant_key_namespace(None, "clave-x") == "platform"


def test_namespace_no_lleva_material_de_clave():
    clave = "una-clave-muy-secreta-98765"
    ns = tenant_key_namespace(7, clave)
    assert clave not in ns
    assert "8765" not in ns  # ni siquiera el last4: el prefijo sale en logs/Redis
    assert ns.startswith("t7:k")


# ---- Servicio: cifrado, catalogo cerrado y roundtrip ----


def _service_settings() -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        research_auth_secret="local-fallback-secret-with-at-least-32-bytes",
        llm_settings_encryption_key="explicit-encryption-key-with-32-bytes!",
    )


def test_servicio_cifra_descifra_y_rechaza_fuera_de_catalogo() -> None:
    init_db()
    settings = _service_settings()
    with SessionLocal() as db:
        tenant = Tenant(external_id=f"svc-{uuid4().hex[:8]}", name="svc")
        db.add(tenant)
        db.flush()
        db.info["tenant_id"] = tenant.id
        row = provider_svc.save_key(db, tenant.id, "fmp", API_KEY, settings)
        db.commit()
        assert row.api_key_last4 == "0001"
        # Nunca en claro en la fila persistida.
        assert API_KEY not in (row.api_key_ciphertext or "")
        # Roundtrip: el conector podra recuperarla cuando se cablee su fase.
        assert provider_svc.stored_api_key(db, tenant.id, "fmp", settings) == API_KEY
        # Catalogo cerrado: fuera del catalogo se rechaza ANTES de tocar datos.
        with pytest.raises(ValueError, match="proveedor_desconocido"):
            provider_svc.save_key(db, tenant.id, "no-existo", "x", settings)
        with pytest.raises(ValueError, match="proveedor_desconocido"):
            provider_svc.delete_key(db, tenant.id, "no-existo")
        with pytest.raises(ValueError, match="proveedor_desconocido"):
            provider_svc.provider_view(db, tenant.id, "no-existo")
        # Clave vacia: rechazo claro.
        with pytest.raises(ValueError, match="clave_vacia"):
            provider_svc.save_key(db, tenant.id, "fmp", "   ", settings)


OLD_ENC_KEY = "clave-antigua-de-cifrado-providers-32-bytes"
NEW_ENC_KEY = "clave-nueva-de-cifrado-providers-mas-de-32"


def _crypto_settings(**extra) -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        research_auth_secret=SECRET,
        llm_settings_encryption_key=NEW_ENC_KEY,
    ).model_copy(update=extra)


def test_stored_api_key_recifra_sobre_rotacion() -> None:
    """Reserva A3 (4): una clave cifrada con la clave PREVIOUS se re-cifra
    en caliente con la actual al leerla (misma politica que LLM)."""
    from app.core.llm_settings_crypto import decrypt_api_key, encrypt_api_key, needs_reencryption

    init_db()
    old_settings = _crypto_settings(llm_settings_encryption_key=OLD_ENC_KEY)
    rotated = _crypto_settings(llm_settings_encryption_key_previous=OLD_ENC_KEY)
    with SessionLocal() as db:
        tenant = Tenant(external_id=f"rot-{uuid4()}", name="rot", status="active")
        db.add(tenant)
        db.flush()
        cipher_old = encrypt_api_key(API_KEY, old_settings)
        row = provider_svc.save_key(db, tenant.id, "fmp", API_KEY, rotated)
        row.api_key_ciphertext = cipher_old
        db.flush()
        assert needs_reencryption(row.api_key_ciphertext, rotated)
        assert provider_svc.stored_api_key(db, tenant.id, "fmp", rotated) == API_KEY
        db.flush()
        assert not needs_reencryption(row.api_key_ciphertext, rotated)
        # El sobre nuevo NO depende de la clave anterior.
        assert decrypt_api_key(row.api_key_ciphertext, _crypto_settings()) == API_KEY


def test_export_no_expone_ciphertext_de_providers() -> None:
    """Reserva A3 (3): el export de privacidad lleva last4 pero NUNCA el
    ciphertext ni la clave de la fuente."""
    from app.services.privacy_service import PrivacyService

    init_db()
    with SessionLocal() as db:
        tenant = Tenant(external_id=f"exp-{uuid4()}", name="exp", status="active")
        db.add(tenant)
        db.flush()
        provider_svc.save_key(db, tenant.id, "fmp", API_KEY, _crypto_settings())
        db.commit()
        db.info["tenant_id"] = tenant.id
        db.info["user_id"] = "export-user"
        data = PrivacyService().export_account(db)
    rows = data["tenant_provider_settings"]
    assert len(rows) == 1
    assert "api_key_ciphertext" not in rows[0]
    assert API_KEY not in json.dumps(rows)
    # last4 tampoco viaja (SENSITIVE_COLUMNS es mas estricta que la vista
    # GET, que si lo muestra al owner): el export no lleva nada de la clave.
    assert "api_key_last4" not in rows[0]


def test_save_key_concurrente_actualiza_la_fila_ganadora(monkeypatch) -> None:
    """Reserva A3 (2): dos PUT sin fila previa; uno gana la insercion y el
    otro, en vez de IntegrityError (500), actualiza la fila ganadora."""
    init_db()
    with SessionLocal() as db:
        tenant = Tenant(external_id=f"conc-{uuid4()}", name="conc", status="active")
        db.add(tenant)
        db.flush()
        tenant_id = tenant.id
        provider_svc.save_key(db, tenant_id, "fmp", "clave-ganadora-1111", _crypto_settings())
        db.commit()
    real_read_row = provider_svc.read_row
    calls = {"n": 0}

    def stale_read_row(db, tid, pid):
        calls["n"] += 1
        if calls["n"] == 1:
            return None  # la carrera: este PUT no vio la fila del otro
        return real_read_row(db, tid, pid)

    monkeypatch.setattr(provider_svc, "read_row", stale_read_row)
    with SessionLocal() as db:
        row = provider_svc.save_key(db, tenant_id, "fmp", API_KEY, _crypto_settings())
        assert row.api_key_last4 == API_KEY[-4:]
        db.commit()
    with SessionLocal() as db:
        assert provider_svc.stored_api_key(db, tenant_id, "fmp", _crypto_settings()) == API_KEY
