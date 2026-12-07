"""Bateria 2 (watchlist): escrituras de watchlist y DCA entre tenants, a nivel de ruta.

Mismo patron que test_portfolio_write_cross_tenant.py: las rutas cargan por
symbol del catalogo compartido o por id; la barrera es el criteria de sesion
(+ tenant_filters explicitos en DcaAlertOverride). Los tests existentes de
watchlist/dca son de un solo tenant o de servicio.

Sondas (firma ligada real, dos tenants, verificacion en BD):
1. B da de alta el MISMO simbolo que A vigila -> 201 en lo suyo, fila de A
   intacta y sin items nuevos en A.
2. B borra el simbolo que solo A vigila -> 404, item de A intacto.
3. B fija el override DCA de un simbolo que no vigila -> 404; el override
   de A intacto.
4. B vigila el simbolo y ENTONCES fija su override -> 200 en lo suyo; el
   override de A (otro nivel) intacto.
5. B lanza /dca-signals/evaluate-async -> 202 y el DcaEvaluationRun se
   registra SOLO en el tenant B (0 en A).

Mutante nombrado muerto: `.execution_options(include_all_tenants=True)` en
_find_watch_item -> las sondas 2 y 4 caen (B borra el item de A; el upsert
de B pisa la fila ajena). Verificado aplicandolo.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import Tenant
from app.models.entities import (
    Company,
    DcaAlertOverride,
    DcaEvaluationRun,
    WatchItem,
)
from tests.auth_helpers import auth_settings, signed_request
from tests.test_cross_tenant_probes import _no_network
from tests.test_dca_signals_api import _RedisGate

SECRET = "watchlist-write-xtenant-secret-with-at-least-32-chars"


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
    import redis

    monkeypatch.setattr(redis.Redis, "from_url", lambda *a, **kw: _RedisGate())
    suffix = uuid4().hex[:8]
    client = TestClient(main.app)

    def call(tenant: str, method: str, path: str, json_body=None, params=None):
        return signed_request(
            client,
            SECRET,
            f"{tenant}-{suffix}",
            f"user-{tenant}-{suffix}",
            method,
            path,
            json_body=json_body,
            params=params,
        )

    for who in ("a", "b"):
        assert call(who, "GET", "/api/alerts/rules").status_code == 200

    symbol = f"WL{suffix.upper()}"
    with SessionLocal() as db:
        tenant_a = db.scalar(select(Tenant).where(Tenant.external_id == f"a-{suffix}"))
        assert tenant_a is not None
        company = Company(
            ticker=symbol,
            name="WL Co",
            currency="USD",
            exchange="NASDAQ",
            sector="Tech",
            industry="Test",
            company_type="standard",
            valuation_model="standard_dcf",
        )
        db.add(company)
        db.flush()
        db.info["tenant_id"] = tenant_a.id
        item = WatchItem(symbol=symbol, company="WL Co")
        override = DcaAlertOverride(symbol=symbol, min_level=2)
        db.add_all([item, override])
        db.commit()
        ids = {"item": item.id, "override": override.id, "tenant_a": tenant_a.id}
    return call, ids, symbol, f"b-{suffix}"


def _row(model, row_id: int, tenant_pk: int):
    db = SessionLocal()
    db.info["tenant_id"] = tenant_pk
    try:
        return db.get(model, row_id)
    finally:
        db.close()


def _count(model, tenant_pk: int) -> int:
    db = SessionLocal()
    db.info["tenant_id"] = tenant_pk
    try:
        return db.scalar(select(func.count()).select_from(model))
    finally:
        db.close()


# 1. B vigila el MISMO simbolo: 201 en lo suyo sin tocar la fila de A.
def test_watch_mismo_simbolo_no_contamina_a_a(world):
    call, ids, symbol, _b = world
    res = call("b", "POST", "/api/watchlist", json_body={"symbol": symbol})
    assert res.status_code == 201, res.text
    row = _row(WatchItem, ids["item"], ids["tenant_a"])
    assert row is not None and row.company == "WL Co"
    assert _count(WatchItem, ids["tenant_a"]) == 1


# 2. B borra el simbolo que solo A vigila: 404 e item de A intacto.
def test_delete_watch_ajeno_404_e_intacto(world):
    call, ids, symbol, _b = world
    res = call("b", "DELETE", f"/api/watchlist/{symbol}")
    assert res.status_code == 404, res.text
    assert _row(WatchItem, ids["item"], ids["tenant_a"]) is not None


# 3. B fija override DCA de un simbolo que NO vigila: 404; override de A intacto.
def test_dca_override_sin_vigilar_404_y_el_de_a_intacto(world):
    call, ids, symbol, _b = world
    res = call(
        "b",
        "PUT",
        f"/api/watchlist/{symbol}/dca-alert-min-level",
        json_body={"min_level": 3},
    )
    assert res.status_code == 404, res.text
    row = _row(DcaAlertOverride, ids["override"], ids["tenant_a"])
    assert row is not None and row.min_level == 2


# 4. B vigila el simbolo y fija SU override: 200 en lo suyo; el de A intacto.
def test_dca_override_vigilando_escribe_en_lo_suyo(world):
    call, ids, symbol, _b = world
    assert call("b", "POST", "/api/watchlist", json_body={"symbol": symbol}).status_code == 201
    res = call(
        "b",
        "PUT",
        f"/api/watchlist/{symbol}/dca-alert-min-level",
        json_body={"min_level": 3},
    )
    assert res.status_code == 200, res.text
    row = _row(DcaAlertOverride, ids["override"], ids["tenant_a"])
    assert row is not None and row.min_level == 2


# 5. B lanza la evaluacion DCA manual: 202 y el run se registra solo en B.
def test_dca_evaluate_async_registra_solo_en_b(world):
    call, ids, _symbol, tenant_b_ext = world
    res = call("b", "POST", "/api/watchlist/dca-signals/evaluate-async")
    assert res.status_code == 202, res.text
    assert _count(DcaEvaluationRun, ids["tenant_a"]) == 0
    db = SessionLocal()
    try:
        b_pk = db.scalar(select(Tenant.id).where(Tenant.external_id == tenant_b_ext))
    finally:
        db.close()
    assert _count(DcaEvaluationRun, b_pk) == 1
