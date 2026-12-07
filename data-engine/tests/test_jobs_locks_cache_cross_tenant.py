"""Bateria: jobs, locks e invalidacion de cache entre tenants.

Tres superficies del carril jobs/admin:
1. POST /api/cache/invalidate/{portfolio,dca,all}: la invalidacion por
   tenant NO debe borrar las claves del otro (la de mercado es compartida
   por diseño; invalidate/all la borra y eso es correcto). Redis se
   sustituye por un double en la frontera del modulo: lo que se ejercita es
   la construccion del patron con el segmento de tenant.
2. GET /api/knowledge/jobs: ProcessingJob es TenantOwned; B no ve los jobs
   de A (marcador en entity_id y result).
3. sync_lease de IBKR (servicio): el cerrojo es POR tenant (sqlite: Lock por
   tenant_id; postgres: advisory lock por (namespace, tenant)). Con A
   sosteniendo su lease, un segundo intento en A da SyncBusy pero B entra.

Mutantes nombrados muertos (aplicados y verificados en rojo):
- M-cache: patron de invalidate_portfolio_cache sin el segmento de tenant ->
  B borra las claves de A: sonda 1 roja.
- M-jobs: select de list_jobs con include_all_tenants=True -> B ve el job de
  A: sonda 3 roja.
- M-lease: _LOCAL_LOCKS con clave fija (un solo cerrojo global) -> B recibe
  SyncBusy con A sosteniendo el suyo: sonda 4 roja.
"""

from __future__ import annotations

import fnmatch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import main
from app.core import auth as auth_module
from app.core import cache as cache_module
from app.core.database import SessionLocal, init_db
from app.models import Tenant
from app.models.entities import ProcessingJob
from app.services.ibkr_connection_service import SyncBusy, sync_lease
from tests.auth_helpers import auth_settings, signed_request
from tests.test_cross_tenant_probes import _no_network

SECRET = "jobs-locks-cache-xtenant-secret-32-chars!"


class _FakeRedis:
    """Minimo para la invalidacion: scan por patron + delete."""

    def __init__(self) -> None:
        self.data: dict[str, bytes] = {}

    def set(self, key, value, **_kw):
        self.data[key] = value.encode() if isinstance(value, str) else value

    def get(self, key):
        return self.data.get(key)

    def delete(self, *keys):
        gone = 0
        for key in keys:
            gone += self.data.pop(key, None) is not None
        return gone

    def scan(self, cursor=0, match=None, count=100):
        keys = [k for k in self.data if match is None or fnmatch.fnmatch(k, match)]
        return 0, keys[:count]

    def ping(self):
        return True

    def close(self):
        pass


@pytest.fixture()
def world(monkeypatch):
    _no_network(monkeypatch)
    init_db()
    monkeypatch.setattr(
        auth_module,
        "get_settings",
        lambda: auth_settings(strict=True, secret=SECRET, app_env="test"),
    )
    from app.workers import dramatiq_app

    monkeypatch.setattr(dramatiq_app.broker, "enqueue", lambda message, delay=None: message)
    fake = _FakeRedis()
    monkeypatch.setattr(cache_module, "_redis_client", lambda: fake)
    suffix = uuid4().hex[:8]
    client = TestClient(main.app)

    def call(tenant: str, method: str, path: str, json_body=None):
        return signed_request(
            client,
            SECRET,
            f"{tenant}-{suffix}",
            f"user-{tenant}-{suffix}",
            method,
            path,
            json_body=json_body,
        )

    for who in ("a", "b"):
        assert call(who, "GET", "/api/alerts/rules").status_code == 200

    with SessionLocal() as db:
        ids = {
            "tenant_a": db.scalar(select(Tenant.id).where(Tenant.external_id == f"a-{suffix}")),
            "tenant_b": db.scalar(select(Tenant.id).where(Tenant.external_id == f"b-{suffix}")),
        }
        assert all(ids.values())
    return call, ids, suffix, fake


# 1 y 2. Invalidacion por tenant: B borra las suyas, las de A sobreviven;
# invalidate/all borra la de mercado (compartida por diseño) y sigue sin
# tocar las de A.
def test_cache_invalidate_cross_tenant(world):
    call, ids, _suffix, fake = world
    key_a_pv = f"portfolio_valuation:risk:tenant:{ids['tenant_a']}:default"
    key_b_pv = f"portfolio_valuation:risk:tenant:{ids['tenant_b']}:default"
    key_a_dca = f"dca_schedule:plan:tenant:{ids['tenant_a']}:1"
    key_b_dca = f"dca_schedule:plan:tenant:{ids['tenant_b']}:1"
    key_market = "market_data:quote:MSFT"
    for key in (key_a_pv, key_b_pv, key_a_dca, key_b_dca, key_market):
        fake.set(key, "1")

    res_pv = call("b", "POST", "/api/cache/invalidate/portfolio")
    assert res_pv.status_code == 200, res_pv.text
    res_dca = call("b", "POST", "/api/cache/invalidate/dca")
    assert res_dca.status_code == 200, res_dca.text

    assert key_b_pv not in fake.data and key_b_dca not in fake.data
    assert key_a_pv in fake.data, "B invalido la cache de cartera de A"
    assert key_a_dca in fake.data, "B invalido la cache DCA de A"
    assert key_market in fake.data

    res_all = call("b", "POST", "/api/cache/invalidate/all")
    if res_all.status_code == 404:
        pytest.skip("gate de invalidacion global cerrado en este entorno")
    assert res_all.status_code == 200, res_all.text
    assert key_market not in fake.data  # compartida por diseño
    assert key_a_pv in fake.data and key_a_dca in fake.data


# 3. Jobs de conocimiento: B no ve los de A.
def test_knowledge_jobs_cross_tenant(world):
    call, ids, suffix, _fake = world
    marker_entity = 90_000_000 + int(suffix, 16) % 999_999
    db = SessionLocal()
    db.info["tenant_id"] = ids["tenant_a"]
    try:
        db.add(
            ProcessingJob(
                job_type="knowledge_principle_extraction",
                entity_type="document",
                entity_id=marker_entity,
                result={"note": f"resultado-privado-{suffix}"},
            )
        )
        db.commit()
    finally:
        db.close()

    own = call("a", "GET", "/api/knowledge/jobs")
    assert own.status_code == 200, own.text
    assert str(marker_entity) in own.text

    listed_b = call("b", "GET", "/api/knowledge/jobs")
    assert listed_b.status_code == 200, listed_b.text
    assert str(marker_entity) not in listed_b.text
    assert f"resultado-privado-{suffix}" not in listed_b.text


# 4. Lease de sincronizacion IBKR: por tenant. Con A sosteniendo el suyo, un
# segundo intento de A choca (SyncBusy) pero B entra y sale con normalidad.
def test_sync_lease_es_por_tenant(world):
    _call, ids, _suffix, _fake = world

    def session(tenant_pk: int):
        db = SessionLocal()
        db.info["tenant_id"] = tenant_pk
        return db

    db_a1, db_a2, db_b = session(ids["tenant_a"]), session(ids["tenant_a"]), session(ids["tenant_b"])
    try:
        with sync_lease(db_a1):
            with pytest.raises(SyncBusy), sync_lease(db_a2):
                pass
            with sync_lease(db_b):
                pass  # B entra: el cerrojo de A no es global
        # Y soltado el de A, A vuelve a entrar.
        with sync_lease(db_a2):
            pass
    finally:
        db_a1.close()
        db_a2.close()
        db_b.close()
