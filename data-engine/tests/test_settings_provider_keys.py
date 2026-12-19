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
from app.core.llm_settings_crypto import encrypt_api_key
from app.models.entities import AuditLog, Tenant, TenantProviderSettings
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
        "categories",
        "api_key_configured",
        "api_key_last4",
        "requires_secret",
        "api_secret_configured",
        "api_secret_last4",
    }
    assert body["api_key_configured"] is True
    assert body["api_key_last4"] == "0001"
    assert body["license_note"] is not None  # FMP: plan gratis solo uso personal
    assert API_KEY not in response.text

    listing = signed_request(client, SECRET, tenant, "owner-user", "GET", "/api/settings/providers")
    assert listing.status_code == 200
    providers = listing.json()["providers"]
    assert len(providers) == 14  # catalogo cerrado completo (+alpaca)
    fmp = next(p for p in providers if p["provider_id"] == "fmp")
    assert set(fmp) == {
        "provider_id",
        "name",
        "auth_location",
        "license_note",
        "categories",
        "api_key_configured",
        "api_key_last4",
        "requires_secret",
        "api_secret_configured",
        "api_secret_last4",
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


def test_dos_fuentes_mismo_tenant_no_se_cruzan() -> None:
    """A3 v3 (1): FMP y Finnhub del mismo tenant guardan y leen claves
    distintas. Mata el mutante read_row sin filtro por provider_id."""
    init_db()
    with SessionLocal() as db:
        tenant = Tenant(external_id=f"duo-{uuid4()}", name="duo", status="active")
        db.add(tenant)
        db.flush()
        tid = tenant.id
        provider_svc.save_key(db, tid, "fmp", "clave-fmp-1111", _crypto_settings())
        provider_svc.save_key(db, tid, "finnhub", "clave-finnhub-2222", _crypto_settings())
        db.commit()
    with SessionLocal() as db:
        assert provider_svc.stored_api_key(db, tid, "fmp", _crypto_settings()) == "clave-fmp-1111"
        assert provider_svc.stored_api_key(db, tid, "finnhub", _crypto_settings()) == "clave-finnhub-2222"
        assert provider_svc.read_row(db, tid, "fmp").api_key_last4 == "1111"
        assert provider_svc.read_row(db, tid, "finnhub").api_key_last4 == "2222"


def test_created_by_corrupto_no_es_owner_y_se_adopta_auditado() -> None:
    """A3 v3 (2): un created_by de otro tipo (metadata legacy corrupta) no
    cuenta como owner: el primer escritor adopta el tenant y queda auditado."""
    from sqlalchemy import select as sa_select

    from app.api.routes.settings_providers import _require_settings_owner

    init_db()
    with SessionLocal() as db:
        tenant = Tenant(external_id=f"corrupt-{uuid4()}", name="c", status="active")
        tenant.metadata_ = {"created_by": 12345}
        db.add(tenant)
        db.flush()
        tid = tenant.id
        db.commit()
    with SessionLocal() as db:
        db.info["user_id"] = "nuevo-owner"
        actor = _require_settings_owner(db, tid)
        assert actor == "nuevo-owner"
        row = db.get(Tenant, tid)
        assert row.metadata_["created_by"] == "nuevo-owner"
        events = db.scalars(
            sa_select(AuditLog).where(AuditLog.action == "settings.provider.owner_bootstrap")
        ).all()
        assert len(events) == 1


def test_recifrado_no_sube_key_version_y_guardar_si() -> None:
    """A3 v3 (3): guardar incrementa key_version; el re-cifrado en caliente
    por rotacion NO (misma clave, mismo significado)."""
    from app.core.llm_settings_crypto import encrypt_api_key

    init_db()
    old_settings = _crypto_settings(llm_settings_encryption_key=OLD_ENC_KEY)
    rotated = _crypto_settings(llm_settings_encryption_key_previous=OLD_ENC_KEY)
    with SessionLocal() as db:
        tenant = Tenant(external_id=f"kv-{uuid4()}", name="kv", status="active")
        db.add(tenant)
        db.flush()
        tid = tenant.id
        row = provider_svc.save_key(db, tid, "fmp", API_KEY, rotated)
        assert row.key_version == 1
        row.api_key_ciphertext = encrypt_api_key(API_KEY, old_settings)
        db.flush()
        provider_svc.stored_api_key(db, tid, "fmp", rotated)
        db.flush()
        assert row.key_version == 1  # re-cifrado: misma clave, sin bump
        row = provider_svc.save_key(db, tid, "fmp", "clave-nueva-9999", rotated)
        assert row.key_version == 2  # clave nueva: bump
        db.commit()


def test_adopcion_sobrevive_al_rollback_del_upsert(monkeypatch) -> None:
    """A3 v3: si el upsert por IntegrityError hace rollback, la adopcion de
    owner (confirmada antes) NO se descarta: nadie guarda una clave sin que
    el sistema recuerde quien es el owner."""
    from app.api.routes.settings_providers import _require_settings_owner

    init_db()
    with SessionLocal() as db:
        tenant = Tenant(external_id=f"race-{uuid4()}", name="race", status="active")
        db.add(tenant)
        db.flush()
        tid = tenant.id
        db.commit()
    with SessionLocal() as db:
        db.info["user_id"] = "owner-race"
        _require_settings_owner(db, tid)  # adopta y confirma
    # El otro PUT gana la insercion (fila ya confirmada en su sesion).
    with SessionLocal() as db2:
        other = TenantProviderSettings(tenant_id=tid, provider_id="fmp")
        other.api_key_ciphertext = encrypt_api_key("clave-ganadora-7777", _crypto_settings())
        other.api_key_last4 = "7777"
        other.key_version = 1
        db2.add(other)
        db2.commit()
    with SessionLocal() as db:
        real_read_row = provider_svc.read_row
        calls = {"n": 0}

        def stale_read_row(db2, t, p):
            calls["n"] += 1
            if calls["n"] == 1:
                return None
            return real_read_row(db2, t, p)

        monkeypatch.setattr(provider_svc, "read_row", stale_read_row)
        row = provider_svc.save_key(db, tid, "fmp", API_KEY, _crypto_settings())
        assert row.api_key_last4 == API_KEY[-4:]
        db.commit()
    with SessionLocal() as db:
        assert db.get(Tenant, tid).metadata_["created_by"] == "owner-race"
        assert provider_svc.stored_api_key(db, tid, "fmp", _crypto_settings()) == API_KEY


def test_dos_espacios_solo_ven_su_configuracion(client: TestClient) -> None:
    """Aislamiento entre espacios: ni ver, ni borrar la clave del otro."""
    tenant_a = f"pg-iso-a-{uuid4().hex[:8]}"
    tenant_b = f"pg-iso-b-{uuid4().hex[:8]}"
    saved = signed_request(
        client, SECRET, tenant_a, "owner-a", "PUT",
        "/api/settings/providers/fmp", json_body={"api_key": API_KEY},
    )
    assert saved.status_code == 200, saved.text

    listing_b = signed_request(client, SECRET, tenant_b, "owner-b", "GET", "/api/settings/providers")
    assert listing_b.status_code == 200
    fmp_b = next(p for p in listing_b.json()["providers"] if p["provider_id"] == "fmp")
    assert fmp_b["api_key_configured"] is False
    assert fmp_b["api_key_last4"] is None
    assert API_KEY not in listing_b.text

    # Borrar desde B (idempotente, sin fila propia) no toca la clave de A.
    deleted_b = signed_request(
        client, SECRET, tenant_b, "owner-b", "DELETE", "/api/settings/providers/fmp"
    )
    assert deleted_b.status_code == 200
    listing_a = signed_request(client, SECRET, tenant_a, "owner-a", "GET", "/api/settings/providers")
    fmp_a = next(p for p in listing_a.json()["providers"] if p["provider_id"] == "fmp")
    assert fmp_a["api_key_configured"] is True
    assert fmp_a["api_key_last4"] == "0001"


def test_alpaca_exige_par_clave_secreto_y_ninguno_sale(client: TestClient) -> None:
    tenant = f"pg-alpaca-{uuid4().hex[:8]}"
    sin_secreto = signed_request(
        client, SECRET, tenant, "owner-user", "PUT",
        "/api/settings/providers/alpaca", json_body={"api_key": "PKALPACA12340001"},
    )
    assert sin_secreto.status_code == 422
    con_secreto = signed_request(
        client, SECRET, tenant, "owner-user", "PUT",
        "/api/settings/providers/alpaca",
        json_body={"api_key": "PKALPACA12340001", "api_secret": "secreto-alpaca-0002"},
    )
    assert con_secreto.status_code == 200, con_secreto.text
    body = con_secreto.json()
    assert body["requires_secret"] is True
    assert body["api_key_configured"] is True and body["api_key_last4"] == "0001"
    assert body["api_secret_configured"] is True and body["api_secret_last4"] == "0002"
    assert "PKALPACA12340001" not in con_secreto.text
    assert "secreto-alpaca-0002" not in con_secreto.text
    # En BD solo sobres cifrados, nunca el par en claro.
    row = _tenant_row(tenant)
    with SessionLocal() as db:
        stored = db.execute(
            select(TenantProviderSettings).where(
                TenantProviderSettings.tenant_id == row.id,
                TenantProviderSettings.provider_id == "alpaca",
            )
        ).scalar_one()
        assert stored.api_key_ciphertext and "PKALPACA" not in stored.api_key_ciphertext
        assert stored.api_secret_ciphertext and "secreto-alpaca" not in stored.api_secret_ciphertext
        # El conector si recupera el par exacto de ESTE tenant.
        assert provider_svc.stored_api_key(db, row.id, "alpaca") == "PKALPACA12340001"
        assert provider_svc.stored_api_secret(db, row.id, "alpaca") == "secreto-alpaca-0002"
    events = _audit_rows(row.id, "settings.provider.update")
    blob = json.dumps([e.after_state for e in events])
    assert "secreto-alpaca" not in blob and "PKALPACA" not in blob
    # Un secreto en una fuente de clave unica se rechaza, no se guarda.
    sobra = signed_request(
        client, SECRET, tenant, "owner-user", "PUT",
        "/api/settings/providers/fmp",
        json_body={"api_key": API_KEY, "api_secret": "secreto-que-sobra"},
    )
    assert sobra.status_code == 422
