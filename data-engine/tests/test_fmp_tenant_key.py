"""FMP con clave de tenant (BYOK pieza 6d).

Con clave de tenant: las peticiones llevan ESA clave en ?apikey=. Sin
clave de tenant: la global de ajustes, comportamiento identico al de
siempre. FMP enforcea su cuota diaria en servidor (429 con retry/backoff
ya existente): no hay limiter ni cache en cliente que namespacer. La
ruta POST /api/companies/{ticker}/refresh/fmp paga con la clave del
tenant de la request cuando existe.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

from app.api.routes import companies as c
from app.core.config import Settings
from app.core.database import SessionLocal, init_db
from app.models.entities import Tenant
from app.services import tenant_provider_settings_service as provider_svc
from app.services.connectors import fmp
from app.services.connectors.fmp import FMPClient

SECRET = "fmp-tenant-test-secret-with-at-least-32-chars"
TENANT_KEY = "fmp-clave-del-tenant-0001"
PLATFORM_KEY = "fmp-clave-plataforma-0000"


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
        tenant = Tenant(external_id=f"fmp-{uuid4().hex[:8]}", name="fmp", status="active")
        db.add(tenant)
        db.flush()
        tid = tenant.id
        if key is not None:
            provider_svc.save_key(db, tid, "fmp", key, _crypto_settings())
        db.commit()
        return tid


def test_sin_clave_tenant_cliente_global(monkeypatch) -> None:
    monkeypatch.setenv("FMP_API_KEY", PLATFORM_KEY)
    from app.core.config import get_settings

    get_settings.cache_clear()
    tid = _tenant_with_key(monkeypatch, None)
    with SessionLocal() as db:
        client = fmp.client_for_tenant(db, tid)
    assert isinstance(client, FMPClient)
    assert client._api_key_override is None
    assert client._api_key() == PLATFORM_KEY
    assert client.configured() is True


def test_con_clave_tenant_la_peticion_lleva_esa_clave(monkeypatch) -> None:
    monkeypatch.delenv("FMP_API_KEY", raising=False)
    from app.core.config import get_settings

    get_settings.cache_clear()
    tid = _tenant_with_key(monkeypatch)
    with SessionLocal() as db:
        client = fmp.client_for_tenant(db, tid)
    assert client._api_key() == TENANT_KEY
    assert client.configured() is True  # sin clave global tambien configurado

    capturados: list[dict] = []

    class _Resp:
        def raise_for_status(self) -> None:
            return None

        def json(self):
            return [{"ok": True}]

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

    monkeypatch.setattr(fmp.httpx, "AsyncClient", _FakeAsyncClient)
    asyncio.run(client.company_profile("AAPL"))
    assert capturados, "la peticion no salio"
    assert capturados[0]["apikey"] == TENANT_KEY
    assert capturados[0]["symbol"] == "AAPL"


def test_override_explicito_gana_a_la_global(monkeypatch) -> None:
    monkeypatch.setenv("FMP_API_KEY", PLATFORM_KEY)
    from app.core.config import get_settings

    get_settings.cache_clear()
    assert FMPClient(api_key=TENANT_KEY)._api_key() == TENANT_KEY
    assert FMPClient()._api_key() == PLATFORM_KEY
    assert FMPClient(api_key="")._api_key() == PLATFORM_KEY


def test_ruta_refresh_fmp_paga_con_la_clave_del_tenant(monkeypatch) -> None:
    """Consumidor real: la request con tenant usa client_for_tenant."""
    from tests.test_thin_routes_batch17 import _threadpool_ejecutor

    _threadpool_ejecutor(monkeypatch)
    monkeypatch.setattr(c, "resolve_company", lambda db, ticker: SimpleNamespace(id=1))
    refresh = MagicMock(return_value={"facts_imported": 3})
    monkeypatch.setattr(c, "FinancialIngestionService", lambda: SimpleNamespace(refresh_from_fmp=refresh))
    cliente_tenant = SimpleNamespace(tag="cliente-del-tenant")
    factory = MagicMock(return_value=cliente_tenant)
    monkeypatch.setattr(c, "fmp_client_for_tenant", factory)
    db = MagicMock()
    db.info = {"tenant_id": 7}
    salida = asyncio.run(c.refresh_fmp_financials("ASTS", db=db))
    assert salida == {"facts_imported": 3}
    factory.assert_called_once_with(db, 7)
    assert refresh.call_args.kwargs["client"] is cliente_tenant


def test_ruta_refresh_fmp_sin_tenant_usa_cliente_global(monkeypatch) -> None:
    from tests.test_thin_routes_batch17 import _threadpool_ejecutor

    _threadpool_ejecutor(monkeypatch)
    monkeypatch.setattr(c, "resolve_company", lambda db, ticker: SimpleNamespace(id=1))
    refresh = MagicMock(return_value={"facts_imported": 1})
    monkeypatch.setattr(c, "FinancialIngestionService", lambda: SimpleNamespace(refresh_from_fmp=refresh))
    cliente_global = SimpleNamespace(tag="cliente-global")
    monkeypatch.setattr(c, "FMPClient", lambda: cliente_global)
    factory = MagicMock(side_effect=AssertionError("no debe resolverse clave sin tenant"))
    monkeypatch.setattr(c, "fmp_client_for_tenant", factory)
    db = MagicMock()
    db.info = {}
    salida = asyncio.run(c.refresh_fmp_financials("ASTS", db=db))
    assert salida == {"facts_imported": 1}
    factory.assert_not_called()
    assert refresh.call_args.kwargs["client"] is cliente_global


def test_override_solo_espacios_cae_a_la_global(monkeypatch) -> None:
    """Hueco menor de #7230: una clave override de solo espacios no cuenta."""
    monkeypatch.setenv("FMP_API_KEY", PLATFORM_KEY)
    from app.core.config import get_settings

    get_settings.cache_clear()
    assert FMPClient(api_key="   ")._api_key_override is None
    assert FMPClient(api_key="   ")._api_key() == PLATFORM_KEY
    assert FMPClient(api_key=f"  {TENANT_KEY}  ")._api_key() == TENANT_KEY
