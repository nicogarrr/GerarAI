"""refresh_propicks_prices (actor) y error de freeze_propicks_snapshot: solo tests.

Fija el lease por tenant, el presupuesto de 20 min, el orden sesion -> lease,
el cierre de la sesion en cada salida y la liberacion del lease.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.workers import dramatiq_app as worker


@pytest.fixture()
def env(monkeypatch):
    e = SimpleNamespace(db=MagicMock(), rolled=[], handled=[], acquired=[], released=[], events=[], lease="L")
    e.db.info = {"tenant_id": 7}

    def session(tenant, user):
        e.events.append(("session", tenant, user))
        return e.db

    def acquire(key, ttl_seconds, redis_url=None):
        e.acquired.append((key, ttl_seconds))
        e.events.append(("acquire", key))
        return e.lease

    def release(key, lease, redis_url=None):
        e.released.append((key, lease))

    def handle(actor, exc, **ctx):
        e.handled.append((actor, exc, ctx))
        return {"status": "error", "actor": actor}

    monkeypatch.setattr(worker, "_session", session)
    monkeypatch.setattr(worker, "_rollback", lambda db: e.rolled.append(db))
    monkeypatch.setattr(worker, "_handle_actor_error", handle)
    monkeypatch.setattr(worker, "acquire_job_lease", acquire)
    monkeypatch.setattr(worker, "release_job_lease", release)
    monkeypatch.setattr(worker, "_lease_redis_url", lambda: "redis://x")
    return e


def _patch_refresh(monkeypatch, fn):
    monkeypatch.setattr("app.services.propicks_price_service.refresh_propicks_prices", fn)


def test_refresh_ok_uses_budget_and_tenant_lease_and_cleans_up(env, monkeypatch):
    seen = {}

    def refresh(db, budget_seconds):
        seen["db"], seen["budget"] = db, budget_seconds
        return {"status": "ok", "symbols": 3}

    _patch_refresh(monkeypatch, refresh)
    out = worker.refresh_propicks_prices.fn(tenant_id=7, user_id="u")
    assert out == {"actor": "refresh_propicks_prices", "status": "ok", "symbols": 3}
    assert seen == {"db": env.db, "budget": worker.PROPICKS_PRICES_BUDGET_SECONDS}
    assert worker.PROPICKS_PRICES_BUDGET_SECONDS == 20 * 60
    assert env.acquired == [("refresh_propicks_prices:7", 3600)]
    assert env.released == [("refresh_propicks_prices:7", "L")]
    env.db.close.assert_called_once_with()
    assert env.rolled == []


def test_refresh_opens_the_session_before_taking_the_lease(env, monkeypatch):
    _patch_refresh(monkeypatch, lambda db, budget_seconds: {})
    worker.refresh_propicks_prices.fn(tenant_id=7, user_id="u")
    assert [e[0] for e in env.events] == ["session", "acquire"]
    assert env.events[0] == ("session", 7, "u")


def test_refresh_skips_when_the_lease_is_held(env, monkeypatch):
    env.lease = None
    called = []
    _patch_refresh(monkeypatch, lambda db, budget_seconds: called.append(1))
    out = worker.refresh_propicks_prices.fn(tenant_id=7, user_id="u")
    assert out == {"status": "skipped", "actor": "refresh_propicks_prices", "reason": "lease_held"}
    assert called == []
    assert env.released == []
    env.db.close.assert_called_once_with()


def test_refresh_lease_scope_is_per_tenant(env, monkeypatch):
    _patch_refresh(monkeypatch, lambda db, budget_seconds: {})
    worker.refresh_propicks_prices.fn(tenant_id=7, user_id="u")
    worker.refresh_propicks_prices.fn(tenant_id=8, user_id="u")
    assert [k for k, _ in env.acquired] == ["refresh_propicks_prices:7", "refresh_propicks_prices:8"]


def test_refresh_closes_the_session_if_acquiring_the_lease_fails(env, monkeypatch):
    def acquire(key, ttl_seconds, redis_url=None):
        raise ConnectionError("redis caido")

    monkeypatch.setattr(worker, "acquire_job_lease", acquire)
    with pytest.raises(ConnectionError):
        worker.refresh_propicks_prices.fn(tenant_id=7, user_id="u")
    env.db.close.assert_called_once_with()
    assert env.released == []


def test_refresh_error_rolls_back_releases_the_lease_and_closes(env, monkeypatch):
    boom = ValueError("yfinance")

    def refresh(db, budget_seconds):
        raise boom

    _patch_refresh(monkeypatch, refresh)
    out = worker.refresh_propicks_prices.fn(tenant_id=7, user_id="u")
    assert out == {"status": "error", "actor": "refresh_propicks_prices"}
    assert env.handled == [("refresh_propicks_prices", boom, {"tenant_id": 7})]
    assert env.rolled == [env.db]
    assert env.released == [("refresh_propicks_prices:7", "L")]
    env.db.close.assert_called_once_with()


def test_refresh_session_error_never_takes_a_lease(env, monkeypatch):
    def session(tenant, user):
        raise ValueError("tenant inactivo")

    monkeypatch.setattr(worker, "_session", session)
    with pytest.raises(ValueError):
        worker.refresh_propicks_prices.fn(tenant_id=7, user_id="u")
    assert env.acquired == [] and env.released == []


def test_freeze_snapshot_error_rolls_back_and_closes(env, monkeypatch):
    boom = RuntimeError("congelado")

    def fail(db):
        raise boom

    monkeypatch.setattr("app.services.propicks_snapshot_service.freeze_monthly_snapshot", fail)
    out = worker.freeze_propicks_snapshot.fn(tenant_id=7, user_id="u")
    assert out == {"status": "error", "actor": "freeze_propicks_snapshot"}
    assert env.handled == [("freeze_propicks_snapshot", boom, {"tenant_id": 7})]
    assert env.rolled == [env.db]
    env.db.close.assert_called_once_with()


def test_freeze_snapshot_session_error_is_handled_without_rollback(env, monkeypatch):
    boom = ValueError("tenant inactivo")

    def session(tenant, user):
        raise boom

    monkeypatch.setattr(worker, "_session", session)
    out = worker.freeze_propicks_snapshot.fn(tenant_id=7, user_id="u")
    assert out == {"status": "error", "actor": "freeze_propicks_snapshot"}
    assert env.handled == [("freeze_propicks_snapshot", boom, {"tenant_id": 7})]
    assert env.rolled == []


def test_freeze_snapshot_ok_returns_the_real_month_and_passed_count(env, monkeypatch):
    monkeypatch.setattr(
        "app.services.propicks_snapshot_service.freeze_monthly_snapshot",
        lambda db: SimpleNamespace(month="2026-12", passed_count=17),
    )
    out = worker.freeze_propicks_snapshot.fn(tenant_id=7, user_id="u")
    assert out == {"actor": "freeze_propicks_snapshot", "month": "2026-12", "passed_count": 17}
    env.db.close.assert_called_once_with()
    assert env.rolled == []


def test_freeze_snapshot_without_snapshot_reports_no_month_and_zero(env, monkeypatch):
    monkeypatch.setattr("app.services.propicks_snapshot_service.freeze_monthly_snapshot", lambda db: None)
    out = worker.freeze_propicks_snapshot.fn(tenant_id=7, user_id="u")
    assert out == {"actor": "freeze_propicks_snapshot", "month": None, "passed_count": 0}
    env.db.close.assert_called_once_with()


def test_refresh_acquire_failure_closes_exactly_once_and_rolls_nothing(env, monkeypatch):
    def acquire(key, ttl_seconds, redis_url=None):
        raise ConnectionError("redis caido")

    monkeypatch.setattr(worker, "acquire_job_lease", acquire)
    called = []
    _patch_refresh(monkeypatch, lambda db, budget_seconds: called.append(1))
    with pytest.raises(ConnectionError):
        worker.refresh_propicks_prices.fn(tenant_id=7, user_id="u")
    assert env.db.close.call_count == 1
    assert called == [] and env.rolled == [] and env.released == [] and env.handled == []
