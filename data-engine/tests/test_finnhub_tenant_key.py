"""Finnhub con clave de tenant (BYOK pieza 6e).

Con clave de tenant: las peticiones llevan ESA clave en ?token=. Sin
clave de tenant: la global de ajustes, comportamiento identico al de
siempre. El pacer global compartido se mantiene para todos los carriles
(conservador). Consumidor real: el actor backfill_finnhub_profiles
(tenant_id) resuelve la clave del tenant y la pasa al servicio.
"""

from __future__ import annotations

import asyncio
from unittest.mock import Mock
from uuid import uuid4

from app.core.config import Settings
from app.core.database import SessionLocal, init_db
from app.models.entities import Tenant
from app.services import finnhub_profile_backfill as backfill_module
from app.services import tenant_provider_settings_service as provider_svc
from app.services.connectors import finnhub as finnhub_connector
from app.services.connectors.finnhub import FinnhubClient
from app.workers import dramatiq_app as worker
from app.workers import rate_limit_retry

SECRET = "finnhub-tenant-test-secret-with-32-chars"
TENANT_KEY = "finnhub-clave-del-tenant-0001"
PLATFORM_KEY = "finnhub-clave-plataforma-00"


def _crypto_settings() -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        research_auth_secret=SECRET,
        llm_settings_encryption_key="y" * 40,
    )


def _tenant_with_key(monkeypatch, key: str | None = TENANT_KEY) -> int:
    init_db()
    monkeypatch.setenv("LLM_SETTINGS_ENCRYPTION_KEY", "y" * 40)
    from app.core.config import get_settings

    get_settings.cache_clear()
    with SessionLocal() as db:
        tenant = Tenant(external_id=f"fh-{uuid4().hex[:8]}", name="fh", status="active")
        db.add(tenant)
        db.flush()
        tid = tenant.id
        if key is not None:
            provider_svc.save_key(db, tid, "finnhub", key, _crypto_settings())
        db.commit()
        return tid


def test_sin_clave_tenant_cliente_global(monkeypatch) -> None:
    monkeypatch.setenv("FINNHUB_API_KEY", PLATFORM_KEY)
    from app.core.config import get_settings

    get_settings.cache_clear()
    tid = _tenant_with_key(monkeypatch, None)
    with SessionLocal() as db:
        client = finnhub_connector.client_for_tenant(db, tid)
    assert isinstance(client, FinnhubClient)
    assert client._api_key_override is None
    assert client._api_key() == PLATFORM_KEY


def test_con_clave_tenant_el_token_es_el_del_tenant(monkeypatch) -> None:
    monkeypatch.delenv("FINNHUB_API_KEY", raising=False)
    from app.core.config import get_settings

    get_settings.cache_clear()
    tid = _tenant_with_key(monkeypatch)
    with SessionLocal() as db:
        client = finnhub_connector.client_for_tenant(db, tid)
    assert client._api_key() == TENANT_KEY
    assert client.configured() is True

    capturados: list[dict] = []

    class _Resp:
        def raise_for_status(self) -> None:
            return None

        def json(self):
            return {"c": 1.0, "t": 1700000000}

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args) -> None:
            return None

        async def get(self, url, params=None, **kwargs):
            capturados.append(params)
            return _Resp()

    class _PacerNulo:
        async def wait(self) -> None:
            return None

    monkeypatch.setattr(finnhub_connector.httpx, "AsyncClient", _FakeAsyncClient)
    monkeypatch.setattr(finnhub_connector, "_pacer", _PacerNulo())
    asyncio.run(client.quote("AAPL"))
    assert capturados, "la peticion no salio"
    assert capturados[0]["token"] == TENANT_KEY
    assert capturados[0]["symbol"] == "AAPL"


def test_override_explicito_gana_a_la_global(monkeypatch) -> None:
    monkeypatch.setenv("FINNHUB_API_KEY", PLATFORM_KEY)
    from app.core.config import get_settings

    get_settings.cache_clear()
    assert FinnhubClient(api_key=TENANT_KEY)._api_key() == TENANT_KEY
    assert FinnhubClient()._api_key() == PLATFORM_KEY
    assert FinnhubClient(api_key="")._api_key() == PLATFORM_KEY


def test_backfill_service_usa_la_clave_del_tenant() -> None:
    capturados: list[dict] = []

    class _Resp:
        status_code = 200

        def json(self):
            return {"c": 1.0, "t": 1700000000}

    class _FakeSyncClient:
        def get(self, url, params=None, **kwargs):
            capturados.append(params)
            return _Resp()

    class _PacerNulo:
        def wait_sync(self) -> None:
            return None

    service = backfill_module.FinnhubProfileBackfill(
        client=_FakeSyncClient(), pacer=_PacerNulo(), api_key=TENANT_KEY
    )
    assert service._get("https://finnhub.io/api/v1/quote", "AAPL") is not None
    assert capturados[0]["token"] == TENANT_KEY


def test_actor_pasa_la_clave_del_tenant_al_servicio(monkeypatch) -> None:
    """Consumidor real: el actor resuelve la clave del tenant y la inyecta."""
    tid = _tenant_with_key(monkeypatch)
    db = Mock(name="db")
    monkeypatch.setattr(worker, "_session", lambda tenant_id, user_id: db)
    monkeypatch.setattr(worker, "_retry_jitter_ms", lambda *a, **k: 0)
    monkeypatch.setattr(finnhub_connector, "finnhub_blocked_for", lambda: 0.0)
    monkeypatch.setattr(rate_limit_retry, "retries_exhausted", lambda: False)
    creados: list[object] = []

    class _FakeService:
        def __init__(self, api_key=None):
            self.api_key = api_key
            creados.append(self)

        def backfill(self, db, *, max_companies=300):
            return {"status": "ok"}

        def close(self):
            return None

    monkeypatch.setattr(backfill_module, "FinnhubProfileBackfill", _FakeService)

    real_session = SessionLocal()
    monkeypatch.setattr(worker, "_session", lambda tenant_id, user_id: real_session)
    try:
        worker.backfill_finnhub_profiles(tenant_id=tid, user_id=None)
    finally:
        real_session.close()
    assert len(creados) == 1
    assert creados[0].api_key == TENANT_KEY


def test_actor_sin_tenant_no_resuelve_clave(monkeypatch) -> None:
    db = Mock(name="db")
    monkeypatch.setattr(worker, "_session", lambda tenant_id, user_id: db)
    monkeypatch.setattr(worker, "_retry_jitter_ms", lambda *a, **k: 0)
    monkeypatch.setattr(finnhub_connector, "finnhub_blocked_for", lambda: 0.0)
    monkeypatch.setattr(rate_limit_retry, "retries_exhausted", lambda: False)
    creados: list[object] = []

    class _FakeService:
        def __init__(self, api_key=None):
            self.api_key = api_key
            creados.append(self)

        def backfill(self, db, *, max_companies=300):
            return {"status": "ok"}

        def close(self):
            return None

    monkeypatch.setattr(backfill_module, "FinnhubProfileBackfill", _FakeService)

    def boom(*args, **kwargs):
        raise AssertionError("no debe resolver clave sin tenant")

    monkeypatch.setattr(provider_svc, "resolve_provider_key", boom)
    worker.backfill_finnhub_profiles(tenant_id=None, user_id=None)
    assert creados[0].api_key is None


def test_actor_resuelve_por_tenant_no_fijo(monkeypatch) -> None:
    """M10: dos tenants distintos reciben claves distintas (nada fijo)."""
    monkeypatch.setattr(worker, "_retry_jitter_ms", lambda *a, **k: 0)
    monkeypatch.setattr(finnhub_connector, "finnhub_blocked_for", lambda: 0.0)
    monkeypatch.setattr(rate_limit_retry, "retries_exhausted", lambda: False)
    monkeypatch.setattr(worker, "_session", lambda tenant_id, user_id: Mock(name="db"))
    monkeypatch.setattr(
        provider_svc,
        "resolve_provider_key",
        lambda db, tenant_id, provider, settings: (f"clave-del-tenant-{tenant_id}", f"t{tenant_id}"),
    )
    creados: list[object] = []

    class _FakeService:
        def __init__(self, api_key=None):
            self.api_key = api_key
            creados.append(self)

        def backfill(self, db, *, max_companies=300):
            return {"status": "ok"}

        def close(self):
            return None

    monkeypatch.setattr(backfill_module, "FinnhubProfileBackfill", _FakeService)
    worker.backfill_finnhub_profiles(tenant_id=7, user_id=None)
    worker.backfill_finnhub_profiles(tenant_id=9, user_id=None)
    assert [c.api_key for c in creados] == ["clave-del-tenant-7", "clave-del-tenant-9"]


def test_override_solo_espacios_cae_a_la_global(monkeypatch) -> None:
    """M14: una clave override de solo espacios no cuenta (conector y backfill)."""
    monkeypatch.setenv("FINNHUB_API_KEY", PLATFORM_KEY)
    from app.core.config import get_settings

    get_settings.cache_clear()
    assert FinnhubClient(api_key="   ")._api_key_override is None
    assert FinnhubClient(api_key="   ")._api_key() == PLATFORM_KEY
    assert FinnhubClient(api_key=f"  {TENANT_KEY}  ")._api_key() == TENANT_KEY
    service = backfill_module.FinnhubProfileBackfill(api_key="   ")
    assert service._api_key_override is None
