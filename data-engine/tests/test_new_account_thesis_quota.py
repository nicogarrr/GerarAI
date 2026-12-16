import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.core import new_account_quota as q

NOW = datetime(2026, 12, 4, 20, 0, tzinfo=UTC)


class Redis:
    def __init__(self):
        self.lock = threading.Lock()
        self.counts = {}

    def eval(self, script, nkeys, key, cap):
        assert script == q._SCRIPT and nkeys == 1
        with self.lock:
            n = self.counts.get(key, 0)
            if n >= cap:
                return 0
            self.counts[key] = n + 1
            return n + 1


class DB:
    def __init__(self, tenant_id=7, created_at=NOW - timedelta(days=1)):
        self.info = {"tenant_id": tenant_id} if tenant_id is not None else {}
        self._tenant = SimpleNamespace(created_at=created_at)

    def get(self, model, pk):
        return self._tenant


def settings(**kw):
    base = dict(new_account_quota_enabled=True, new_account_days=7, new_account_theses_per_day=2)
    base.update(kw)
    return SimpleNamespace(**base)


@pytest.fixture
def redis(monkeypatch):
    r = Redis()
    monkeypatch.setattr("app.core.cache._redis_client", lambda: r)
    monkeypatch.setattr(q, "get_settings", lambda: settings())
    return r


def test_new_account_third_thesis_is_429_with_retry_after(redis):
    db = DB()
    q.reserve_new_account_thesis(db, NOW)
    q.reserve_new_account_thesis(db, NOW)
    with pytest.raises(HTTPException) as e:
        q.reserve_new_account_thesis(db, NOW)
    assert e.value.status_code == 429
    assert e.value.headers["Retry-After"] == str(4 * 3600)
    assert list(redis.counts.values()) == [2]  # el rechazo no consume cupo


def test_next_day_resets(redis):
    db = DB()
    for _ in range(2):
        q.reserve_new_account_thesis(db, NOW)
    q.reserve_new_account_thesis(db, NOW + timedelta(days=1))


def test_old_account_untouched_and_never_hits_redis(monkeypatch, redis):
    db = DB(created_at=NOW - timedelta(days=7))
    monkeypatch.setattr("app.core.cache._redis_client", lambda: pytest.fail("redis"))
    for _ in range(10):
        q.reserve_new_account_thesis(db, NOW)


def test_disabled_is_neutral(monkeypatch, redis):
    monkeypatch.setattr(q, "get_settings", lambda: settings(new_account_quota_enabled=False))
    for _ in range(10):
        q.reserve_new_account_thesis(DB(), NOW)
    assert not redis.counts


def test_unknown_created_at_counts_as_new(redis):
    db = DB(created_at=None)
    q.reserve_new_account_thesis(db, NOW)
    q.reserve_new_account_thesis(db, NOW)
    with pytest.raises(HTTPException):
        q.reserve_new_account_thesis(db, NOW)


def test_naive_created_at_is_read_as_utc(redis):
    assert q.is_new_tenant(datetime(2026, 12, 3, 20, 0), NOW, 7)
    assert not q.is_new_tenant(datetime(2026, 11, 20, 20, 0), NOW, 7)


def test_no_redis_fails_closed(monkeypatch, redis):
    monkeypatch.setattr("app.core.cache._redis_client", lambda: None)
    with pytest.raises(HTTPException) as e:
        q.reserve_new_account_thesis(DB(), NOW)
    assert e.value.status_code == 503


def test_redis_error_fails_closed(monkeypatch, redis):
    class Boom:
        def eval(self, *a):
            raise RuntimeError("down")

    monkeypatch.setattr("app.core.cache._redis_client", lambda: Boom())
    with pytest.raises(HTTPException) as e:
        q.reserve_new_account_thesis(DB(), NOW)
    assert e.value.status_code == 503


def test_tenants_have_separate_counters(redis):
    for t in (1, 2):
        for _ in range(2):
            q.reserve_new_account_thesis(DB(tenant_id=t), NOW)
    assert sorted(redis.counts.values()) == [2, 2]


def test_parallel_calls_never_exceed_cap(redis):
    ok = []

    def call(_):
        try:
            q.reserve_new_account_thesis(DB(), NOW)
            ok.append(1)
        except HTTPException:
            pass

    with ThreadPoolExecutor(20) as pool:
        list(pool.map(call, range(30)))
    assert len(ok) == 2


def test_generate_routes_are_wired_to_the_quota():
    from app.api.routes.thesis import router

    wired = {
        r.path
        for r in router.routes
        if any(d.call is q.enforce_new_account_thesis_quota for d in r.dependant.dependencies)
    }
    assert {"/generate", "/generate-async"} <= wired


def test_real_lua_script_caps_and_sets_ttl(monkeypatch):
    fakeredis = pytest.importorskip("fakeredis")
    pytest.importorskip("lupa")
    r = fakeredis.FakeRedis()
    monkeypatch.setattr("app.core.cache._redis_client", lambda: r)
    monkeypatch.setattr(q, "get_settings", lambda: settings())
    db = DB()
    q.reserve_new_account_thesis(db, NOW)
    q.reserve_new_account_thesis(db, NOW)
    for _ in range(3):
        with pytest.raises(HTTPException):
            q.reserve_new_account_thesis(db, NOW)
    key = f"cavaai:new-account-thesis:7:day:{NOW:%Y%m%d}"
    assert int(r.get(key)) == 2
    assert r.ttl(key) in (172800, 172799)


def test_missing_tenant_fails_closed(redis):
    with pytest.raises(HTTPException) as e:
        q.reserve_new_account_thesis(DB(tenant_id=None), NOW)
    assert e.value.status_code == 403
    assert not redis.counts


def test_missing_tenant_ok_when_disabled(monkeypatch, redis):
    monkeypatch.setattr(q, "get_settings", lambda: settings(new_account_quota_enabled=False))
    q.reserve_new_account_thesis(DB(tenant_id=None), NOW)


def test_script_ttl_is_two_days():
    assert "EXPIRE', KEYS[1], 172800" in q._SCRIPT


def test_workflow_generate_thesis_route_is_capped_before_running(monkeypatch, redis):
    from app.api.routes import workflows as w

    class WDB(DB):
        def scalar(self, *a, **k):
            return SimpleNamespace(ticker="AAPL")

    monkeypatch.setattr(
        w, "begin_run", lambda *a, **k: pytest.fail("workflow ran without quota")
    )
    # La creación del tenant se refiere a NOW. La ruta llama al reloj
    # interno: usar el día de CI lo convertía en una cuenta antigua.
    monkeypatch.setattr(q, "datetime", SimpleNamespace(now=lambda tz: NOW.astimezone(tz)))
    db = WDB()
    payload = w.WorkflowRunRequest(ticker="AAPL")
    for _ in range(2):
        q.reserve_new_account_thesis(db, NOW)
    assert redis.counts == {f"cavaai:new-account-thesis:7:day:{NOW:%Y%m%d}": 2}
    with pytest.raises(HTTPException) as e:
        w.run_workflow("GenerateThesisWorkflow", payload, db=db, idempotency_key=None)
    assert e.value.status_code == 429
    assert e.value.headers == {"Retry-After": "14400"}  # De las 20:00 a medianoche UTC.
