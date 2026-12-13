"""EIA con clave de tenant (BYOK pieza 6): resolvedor + aislamiento de cache.

Sin clave de tenant el comportamiento es el de siempre (clave global de
settings, namespace "platform"). Con clave de tenant, la peticion usa ESA
clave y la cache vive bajo el namespace tenant+hash(clave): los datos
pagados por la cuota de un tenant jamas se sirven a otro ni a la
plataforma. La clave nunca aparece en el namespace.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from uuid import uuid4

import httpx
import pytest

from app.core.config import Settings
from app.core.database import SessionLocal, init_db
from app.models.entities import Tenant
from app.services import energy_flows
from app.services import tenant_provider_settings_service as provider_svc

SECRET = "eia-tenant-test-secret-with-at-least-32-chars"
TENANT_KEY = "eia-clave-del-tenant-0001"
PLATFORM_KEY = "eia-clave-plataforma-0000"


def _crypto_settings() -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        research_auth_secret=SECRET,
        llm_settings_encryption_key="y" * 40,
    )


@pytest.fixture(autouse=True)
def _clean_cache():
    energy_flows._cache.clear()
    yield
    energy_flows._cache.clear()


def _tenant() -> int:
    init_db()
    with SessionLocal() as db:
        tenant = Tenant(external_id=f"eia-{uuid4().hex[:8]}", name="eia", status="active")
        db.add(tenant)
        db.flush()
        tid = tenant.id
        db.commit()
        return tid


def test_resolve_sin_clave_tenant_devuelve_platform() -> None:
    tid = _tenant()
    with SessionLocal() as db:
        key, namespace = provider_svc.resolve_provider_key(db, tid, "eia", _crypto_settings())
    assert key is None
    assert namespace == "platform"


def test_resolve_con_clave_tenant_devuelve_clave_y_namespace_aislado() -> None:
    tid = _tenant()
    with SessionLocal() as db:
        provider_svc.save_key(db, tid, "eia", TENANT_KEY, _crypto_settings())
        db.commit()
        key, namespace = provider_svc.resolve_provider_key(db, tid, "eia", _crypto_settings())
    assert key == TENANT_KEY
    assert namespace != "platform"
    assert TENANT_KEY not in namespace
    assert namespace == provider_svc.tenant_key_namespace(tid, TENANT_KEY)


def test_load_revenue_usa_la_clave_del_tenant_y_cachea_por_namespace(monkeypatch) -> None:
    calls: list[str | None] = []

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"response": {"data": []}}

    def fake_get(url, params=None, timeout=None):
        calls.append(params.get("api_key"))
        return FakeResponse()

    monkeypatch.setattr(energy_flows.httpx, "get", fake_get)
    monkeypatch.setattr(energy_flows, "parse_retail_revenue", lambda rows: ("2024", [], 0.0))

    energy_flows.load_revenue(TENANT_KEY, namespace="t1:kabc")
    energy_flows.load_revenue(TENANT_KEY, namespace="t1:kabc")  # cache del tenant
    energy_flows.load_revenue(PLATFORM_KEY)  # otra cache: la de plataforma
    assert calls == [TENANT_KEY, PLATFORM_KEY]
    assert "t1:kabc" in energy_flows._cache
    assert "platform" in energy_flows._cache


def test_la_clave_no_aparece_en_errores_ni_cache(monkeypatch) -> None:
    def fake_get(url, params=None, timeout=None):
        raise httpx.ConnectError("boom")

    monkeypatch.setattr(energy_flows.httpx, "get", fake_get)
    with pytest.raises(RuntimeError, match="temporarily unavailable") as excinfo:
        energy_flows.load_revenue(TENANT_KEY, namespace="t9:kzzz")
    assert TENANT_KEY not in str(excinfo.value)
    assert TENANT_KEY not in repr(energy_flows._cache)


def test_build_energy_flow_resuelve_clave_del_tenant(monkeypatch) -> None:
    """El wiring: build_energy_flow con db+tenant llama a load_revenue con
    la clave y el namespace del tenant, no con la de plataforma."""
    from app.services.money_flows import FLOW_THEMES

    tid = _tenant()
    llamadas = []

    def fake_load(api_key=None, *, namespace="platform"):
        llamadas.append((api_key, namespace))
        return ("2024", [], 0.0)

    monkeypatch.setattr(energy_flows, "load_revenue", fake_load)
    monkeypatch.setattr(energy_flows, "get_settings", _crypto_settings)
    with SessionLocal() as db:
        provider_svc.save_key(db, tid, "eia", TENANT_KEY, _crypto_settings())
        db.commit()
        energy_flows.build_energy_flow(FLOW_THEMES["utilities"], db, tid)
    assert llamadas == [(TENANT_KEY, provider_svc.tenant_key_namespace(tid, TENANT_KEY))]


def test_build_energy_flow_sin_tenant_usa_plataforma(monkeypatch) -> None:
    from app.services.money_flows import FLOW_THEMES

    llamadas = []

    def fake_load(api_key=None, *, namespace="platform"):
        llamadas.append((api_key, namespace))
        return ("2024", [], 0.0)

    monkeypatch.setattr(energy_flows, "load_revenue", fake_load)
    energy_flows.build_energy_flow(FLOW_THEMES["utilities"])
    assert llamadas == [(None, "platform")]


@pytest.mark.parametrize("date_header", [False, True])
def test_retry_after_is_honored_without_crossing_key_namespace(monkeypatch, date_header):
    clock = [100.0]
    calls = []
    now = datetime(2026, 12, 14, tzinfo=UTC)

    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    def fake_get(url, params=None, timeout=None):
        key = params["api_key"]
        calls.append(key)
        request = httpx.Request("GET", url, params=params)
        if key == TENANT_KEY and calls.count(TENANT_KEY) == 1:
            header = format_datetime(now + timedelta(seconds=3600), usegmt=True) if date_header else "3600"
            return httpx.Response(429, headers={"Retry-After": header}, request=request)
        return httpx.Response(200, json={"response": {"data": []}}, request=request)

    monkeypatch.setattr(energy_flows.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(energy_flows, "datetime", FixedDatetime)
    monkeypatch.setattr(energy_flows.httpx, "get", fake_get)
    monkeypatch.setattr(energy_flows, "parse_retail_revenue", lambda rows: ("2024", [], 0.0))

    def load_tenant():
        return energy_flows.load_revenue(TENANT_KEY, namespace="t1:kabc")

    with pytest.raises(RuntimeError, match="temporarily unavailable") as excinfo:
        load_tenant()
    assert TENANT_KEY not in str(excinfo.value)
    assert energy_flows.load_revenue(PLATFORM_KEY) == ("2024", [], 0.0)
    clock[0] += 3599
    with pytest.raises(RuntimeError, match="temporarily unavailable"):
        load_tenant()
    assert calls == [TENANT_KEY, PLATFORM_KEY]
    clock[0] += 1
    assert load_tenant() == ("2024", [], 0.0)
    assert calls == [TENANT_KEY, PLATFORM_KEY, TENANT_KEY]
