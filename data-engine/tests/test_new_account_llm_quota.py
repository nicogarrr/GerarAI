import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, Response
from starlette.requests import Request

from app.core import new_account_quota as q
from app.core import rate_limit as rl
from app.core.config import get_settings

NOW = datetime(2026, 12, 4, 20, 0, tzinfo=UTC)
PRINCIPAL = SimpleNamespace(user_id="u1", tenant_external_id="tenant-abc", email=None, username=None)


class Redis:
    def __init__(self):
        self.counts = {}

    def eval(self, script, nkeys, key, cap):
        assert script == q._SCRIPT and nkeys == 1
        n = self.counts.get(key, 0)
        if n >= cap:
            return 0
        self.counts[key] = n + 1
        return n + 1


class Session:
    def __init__(self, created_at, opened):
        self._created_at = created_at
        opened.append(1)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def scalar(self, stmt):
        return self._created_at


def cfg(**kw):
    base = dict(new_account_quota_enabled=True, new_account_days=7, new_account_llm_calls_per_day=3, new_account_translations_per_day=5)
    base.update(kw)
    return SimpleNamespace(**base)


@pytest.fixture
def env(monkeypatch):
    r = Redis()
    opened = []
    state = {"created_at": NOW - timedelta(days=1)}
    monkeypatch.setattr("app.core.cache._redis_client", lambda: r)
    monkeypatch.setattr(q, "get_settings", lambda: cfg())
    monkeypatch.setattr(
        "app.core.database.SessionLocal", lambda: Session(state["created_at"], opened)
    )
    return SimpleNamespace(redis=r, opened=opened, state=state)


def test_new_account_hits_daily_llm_cap_then_429(env):
    for _ in range(3):
        q.reserve_new_account_llm_call(PRINCIPAL, NOW)
    with pytest.raises(HTTPException) as e:
        q.reserve_new_account_llm_call(PRINCIPAL, NOW)
    assert e.value.status_code == 429
    assert "Retry-After" in e.value.headers
    assert list(env.redis.counts.values()) == [3]


def test_old_account_untouched_no_redis(monkeypatch, env):
    env.state["created_at"] = NOW - timedelta(days=30)
    monkeypatch.setattr("app.core.cache._redis_client", lambda: pytest.fail("redis"))
    for _ in range(10):
        q.reserve_new_account_llm_call(PRINCIPAL, NOW)


def test_tenant_without_row_counts_as_new(env):
    env.state["created_at"] = None
    for _ in range(3):
        q.reserve_new_account_llm_call(PRINCIPAL, NOW)
    with pytest.raises(HTTPException):
        q.reserve_new_account_llm_call(PRINCIPAL, NOW)


def test_disabled_opens_no_session_and_no_counter(monkeypatch, env):
    monkeypatch.setattr(q, "get_settings", lambda: cfg(new_account_quota_enabled=False))
    for _ in range(10):
        q.reserve_new_account_llm_call(PRINCIPAL, NOW)
    assert not env.opened and not env.redis.counts


def test_no_principal_is_noop(env):
    q.reserve_new_account_llm_call(None, NOW)
    assert not env.opened


def test_lookup_failure_fails_closed(monkeypatch, env):
    def boom():
        raise RuntimeError("db down")

    monkeypatch.setattr("app.core.database.SessionLocal", boom)
    with pytest.raises(HTTPException) as e:
        q.reserve_new_account_llm_call(PRINCIPAL, NOW)
    assert e.value.status_code == 503


def test_no_redis_fails_closed(monkeypatch, env):
    monkeypatch.setattr("app.core.cache._redis_client", lambda: None)
    with pytest.raises(HTTPException) as e:
        q.reserve_new_account_llm_call(PRINCIPAL, NOW)
    assert e.value.status_code == 503


def test_tenants_and_scopes_have_separate_counters(env):
    other = SimpleNamespace(tenant_external_id="tenant-xyz")
    for p in (PRINCIPAL, other):
        for _ in range(3):
            q.reserve_new_account_llm_call(p, NOW)
    assert sorted(env.redis.counts.values()) == [3, 3]
    assert all("new-account-llm:" in k for k in env.redis.counts)
    assert "tenant-abc" not in "".join(env.redis.counts)  # solo hash del id externo


def _request(path):
    return Request({"type": "http", "method": "POST", "path": path, "headers": [], "client": ("1.2.3.4", 1)})


def _run_rate_limit(monkeypatch, path, enabled=True):
    settings = get_settings().model_copy(update={"new_account_quota_enabled": enabled, "rate_limit_enabled": True})
    monkeypatch.setattr(rl, "get_settings", lambda: settings)

    async def hit(*a, **k):
        return 1, 0, False

    monkeypatch.setattr(rl, "_record_hit", hit)
    calls = []
    monkeypatch.setattr(
        "app.core.new_account_quota.reserve_new_account_llm_call",
        lambda p, now=None, *, translation=False: calls.append(("translate", p) if translation else p),
    )
    asyncio.run(rl.enforce_rate_limit(_request(path), Response(), PRINCIPAL))
    return calls


@pytest.mark.parametrize(
    "path", ["/api/companies/AAPL/debate", "/api/research/assistant", "/api/chat", "/api/companies/X/infer-inputs"]
)
def test_expensive_routes_are_capped_through_rate_limit(monkeypatch, path):
    assert _run_rate_limit(monkeypatch, path) == [PRINCIPAL]


@pytest.mark.parametrize("path", ["/api/thesis/generate", "/api/thesis/generate-async", "/api/companies/AAPL/quote"])
def test_thesis_generate_and_standard_routes_not_double_counted(monkeypatch, path):
    assert _run_rate_limit(monkeypatch, path) == []


def test_flag_off_rate_limit_does_not_call_quota(monkeypatch):
    assert _run_rate_limit(monkeypatch, "/api/chat", enabled=False) == []


TRANSLATION_PATHS = [
    "/api/news/translate-headline",
    "/api/news/123/translation",
    "/api/news/123/translation/summary",
    "/api/news/123/translation/",
]


@pytest.mark.parametrize("path", TRANSLATION_PATHS)
def test_news_translation_has_own_cap_and_is_not_expensive(monkeypatch, path):
    assert rl._tier_for(path) == "standard"  # no cambia el limite por minuto de la UI
    assert _run_rate_limit(monkeypatch, path) == [("translate", PRINCIPAL)]
    assert _run_rate_limit(monkeypatch, path, enabled=False) == []


@pytest.mark.parametrize(
    "path",
    ["/api/news/ingest", "/api/news/123/second-order", "/api/news/123", "/api/other/translation", "/api/companies/AAPL/quote"],
)
def test_translation_cap_does_not_leak_to_other_routes(monkeypatch, path):
    assert ("translate", PRINCIPAL) not in _run_rate_limit(monkeypatch, path)


def test_translation_cap_is_separate_counter_and_uses_its_own_limit(env):
    for _ in range(5):
        q.reserve_new_account_llm_call(PRINCIPAL, NOW, translation=True)
    with pytest.raises(HTTPException) as e:
        q.reserve_new_account_llm_call(PRINCIPAL, NOW, translation=True)
    assert e.value.status_code == 429
    assert "traducciones" in str(e.value.detail)
    # el cupo LLM caro sigue intacto
    q.reserve_new_account_llm_call(PRINCIPAL, NOW)


def test_translation_old_account_untouched(env):
    env.state["created_at"] = NOW - timedelta(days=30)
    for _ in range(20):
        q.reserve_new_account_llm_call(PRINCIPAL, NOW, translation=True)
    assert env.redis.counts == {}
