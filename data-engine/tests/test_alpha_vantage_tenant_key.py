"""Alpha Vantage con clave de tenant (BYOK pieza 6f).

Contrato declarativo: hoy ningun consumidor con contexto de tenant llama
a client_for_tenant (el unico consumidor en app/ es el health check, sin
tenant). Con clave de tenant: esa clave, presupuesto diario por hash de
CLAVE (la cuota de 25 req/dia es por API key), limiter por clave y cache
por namespace de TENANT. Sin clave: cliente global identico al de
siempre.
"""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.core.config import Settings
from app.core.database import SessionLocal, init_db
from app.models.entities import Tenant
from app.services import tenant_provider_settings_service as provider_svc
from app.services.connectors import alpha_vantage as av

SECRET = "av-tenant-test-secret-with-at-least-32-chars"
TENANT_KEY = "av-clave-del-tenant-0001"
PLATFORM_KEY = "av-clave-plataforma-0000"


def _crypto_settings() -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        research_auth_secret=SECRET,
        llm_settings_encryption_key="y" * 40,
    )


@pytest.fixture(autouse=True)
def _clean_limiters():
    av._AV_LIMITERS_BY_KEY.clear()
    yield
    av._AV_LIMITERS_BY_KEY.clear()


def _tenant_with_key(monkeypatch, key: str | None = TENANT_KEY) -> int:
    init_db()
    monkeypatch.setenv("LLM_SETTINGS_ENCRYPTION_KEY", "y" * 40)
    from app.core.config import get_settings

    get_settings.cache_clear()
    with SessionLocal() as db:
        tenant = Tenant(external_id=f"av-{uuid4().hex[:8]}", name="av", status="active")
        db.add(tenant)
        db.flush()
        tid = tenant.id
        if key is not None:
            provider_svc.save_key(db, tid, "alpha_vantage", key, _crypto_settings())
        db.commit()
        return tid


def test_sin_clave_tenant_cliente_global_identico(monkeypatch) -> None:
    monkeypatch.setenv("ALPHA_VANTAGE_API_KEY", PLATFORM_KEY)
    tid = _tenant_with_key(monkeypatch, None)
    with SessionLocal() as db:
        client = av.client_for_tenant(db, tid)
    assert client.api_key == PLATFORM_KEY
    assert client._limiter is av._av_limiter
    assert client.budget._key_suffix == ""
    assert client._cache_prefix == av._CACHE_KEY_PREFIX
    assert av._AV_LIMITERS_BY_KEY == {}


def test_con_clave_tenant_presupuesto_por_clave_cache_por_tenant(monkeypatch) -> None:
    tid = _tenant_with_key(monkeypatch)
    with SessionLocal() as db:
        client = av.client_for_tenant(db, tid)
    assert client.api_key == TENANT_KEY
    # Presupuesto y limiter por hash de clave; la clave nunca en indices.
    key_hash = av._av_key_hash(TENANT_KEY)
    assert TENANT_KEY not in key_hash
    assert client.budget._key_suffix == f"{key_hash}:"
    day, budget_key = client.budget._today()
    assert budget_key.startswith(f"{av._BUDGET_KEY_PREFIX}{key_hash}:")
    assert client._limiter is av._AV_LIMITERS_BY_KEY[key_hash]
    assert client._limiter is not av._av_limiter
    # Cache por namespace de tenant.
    namespace = provider_svc.tenant_key_namespace(tid, TENANT_KEY)
    assert client._cache_prefix == f"{av._CACHE_KEY_PREFIX}{namespace}:"
    assert TENANT_KEY not in client._cache_prefix


def test_misma_clave_comparte_presupuesto_y_limiter_cache_no(monkeypatch) -> None:
    t1 = _tenant_with_key(monkeypatch, "av-clave-compartida-1111")
    t2 = _tenant_with_key(monkeypatch, "av-clave-compartida-1111")
    t3 = _tenant_with_key(monkeypatch, "av-clave-distinta-22222")
    with SessionLocal() as db1, SessionLocal() as db2, SessionLocal() as db3:
        c1 = av.client_for_tenant(db1, t1)
        c2 = av.client_for_tenant(db2, t2)
        c3 = av.client_for_tenant(db3, t3)
    # La cuota es por API key: misma clave, mismo presupuesto y limiter.
    assert c1.budget._key_suffix == c2.budget._key_suffix
    assert c1._limiter is c2._limiter
    # Claves distintas: presupuestos y limiters distintos.
    assert c1.budget._key_suffix != c3.budget._key_suffix
    assert c1._limiter is not c3._limiter
    # La cache es por tenant aunque compartan clave.
    assert c1._cache_prefix != c2._cache_prefix


def test_presupuesto_de_la_clave_es_independiente_del_global(monkeypatch) -> None:
    """Reservar con la clave del tenant no mueve el contador global."""
    tid = _tenant_with_key(monkeypatch)
    with SessionLocal() as db:
        client = av.client_for_tenant(db, tid)
    tenant_budget = client.budget
    tenant_budget._redis_client_fn = lambda: None
    global_budget = av.AlphaVantageDailyBudget(redis_client_fn=lambda: None)
    assert tenant_budget.reserve() is True
    assert tenant_budget.used_today() == 1
    assert global_budget.used_today() == 0


# --- seguimiento (V13/V14/V2): Redis con namespace y sufijos iguales ---


class _FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    def get(self, key):
        return self.store.get(key)

    def set(self, key, value, ex=None):
        self.store[key] = value


def test_cache_redis_escribe_con_namespace_de_tenant(monkeypatch) -> None:
    """V13: la escritura Redis lleva el prefijo del namespace del tenant."""
    import json

    tid = _tenant_with_key(monkeypatch)
    with SessionLocal() as db:
        client = av.client_for_tenant(db, tid)
    fake = _FakeRedis()
    client._redis_cache_client = lambda: fake
    client._cache_set("clave-peticion", {"payload": {"precio": 1.5}, "fetched_at": "2026-12-08"}, 60)
    namespace = provider_svc.tenant_key_namespace(tid, TENANT_KEY)
    expected = f"{av._CACHE_KEY_PREFIX}{namespace}:clave-peticion"
    assert list(fake.store) == [expected]
    assert TENANT_KEY not in expected
    assert json.loads(fake.store[expected])["payload"] == {"precio": 1.5}


def test_cache_redis_lee_con_namespace_de_tenant(monkeypatch) -> None:
    """V14: una instancia nueva (memoria vacia) lee del Redis compartido por namespace."""
    tid = _tenant_with_key(monkeypatch)
    with SessionLocal() as db:
        c1 = av.client_for_tenant(db, tid)
        c2 = av.client_for_tenant(db, tid)
    fake = _FakeRedis()
    c1._redis_cache_client = lambda: fake
    c2._redis_cache_client = lambda: fake
    c1._cache_set("clave-peticion", {"payload": {"precio": 2.0}, "fetched_at": "2026-12-08"}, 60)
    leido = c2._cache_get("clave-peticion")
    assert leido is not None
    assert leido["payload"] == {"precio": 2.0}
    # Otro tenant no ve ese dato: su lectura va a otro prefijo.
    otro = _tenant_with_key(monkeypatch, "av-clave-de-otro-tenant-9")
    with SessionLocal() as db:
        c3 = av.client_for_tenant(db, otro)
    c3._redis_cache_client = lambda: fake
    assert c3._cache_get("clave-peticion") is None


def test_claves_con_mismo_last4_no_comparten_presupuesto_ni_limiter(monkeypatch) -> None:
    """V2: dos claves con el mismo last4 dan hashes (y cuotas) distintos."""
    k1 = "av-clave-aaaa-0000-1234"
    k2 = "av-clave-bbbb-1111-1234"
    assert k1[-4:] == k2[-4:]
    assert av._av_key_hash(k1) != av._av_key_hash(k2)
    t1 = _tenant_with_key(monkeypatch, k1)
    t2 = _tenant_with_key(monkeypatch, k2)
    with SessionLocal() as db1, SessionLocal() as db2:
        c1 = av.client_for_tenant(db1, t1)
        c2 = av.client_for_tenant(db2, t2)
    assert c1.budget._key_suffix != c2.budget._key_suffix
    assert c1._limiter is not c2._limiter
