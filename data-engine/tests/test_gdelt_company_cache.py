"""refresh_news: las consultas GDELT por empresa se comparten entre tenants (N -> 1)."""

import json

from app.services.connectors.base import ConnectorItem, ConnectorResult
from app.workers import dramatiq_app as worker
from tests.test_worker_refresh_news import _company, env  # noqa: F401  (fixture)


def _result(ticker, **kw):
    item = ConnectorItem(source="gdelt", title=f"News {ticker}", url=f"https://x/{ticker}",
                         summary="s", published_at=None, ticker=ticker)
    return ConnectorResult(source="gdelt", items=[item], **kw)


def test_second_tenant_sweep_reads_cache_and_does_not_poll(env):  # noqa: F811
    _company(env.db, "ACME")
    env.outcomes["ACME"] = _result("ACME")
    first = worker.refresh_news.fn(tenant_id=1, user_id="u", scope="all")
    second = worker.refresh_news.fn(tenant_id=2, user_id="u", scope="all")
    assert env.polls == ["ACME"]                      # una sola peticion GDELT para 2 tenants
    assert first["news_ingested"] == second["news_ingested"] == 1
    assert second["companies_processed"] == 1


def test_cache_is_per_scope_and_query(env):  # noqa: F811
    _company(env.db, "ACME")
    env.outcomes["ACME"] = _result("ACME")
    worker.refresh_news.fn(tenant_id=1, user_id="u", scope="all")
    worker.refresh_news.fn(tenant_id=1, user_id="u", scope="all", max_records=10)
    keys = [k for k in env.redis.store if k.startswith("gdelt:company:")]
    assert len(keys) == 2 and all(k.startswith("gdelt:company:all:") for k in keys)
    assert env.polls == ["ACME", "ACME"]              # otro max_records = otra consulta


def test_explicit_ticker_refresh_never_uses_cache(env):  # noqa: F811
    _company(env.db, "ACME")
    env.outcomes["ACME"] = _result("ACME")
    worker.refresh_news.fn(tenant_id=1, user_id="u", ticker="ACME")
    worker.refresh_news.fn(tenant_id=1, user_id="u", ticker="ACME")
    assert env.polls == ["ACME", "ACME"]
    assert not [k for k in env.redis.store if k.startswith("gdelt:company:")]


def test_partial_or_failed_results_are_not_cached(env):  # noqa: F811
    _company(env.db, "ACME")
    env.outcomes["ACME"] = _result("ACME", errors=["timeout parcial"])
    worker.refresh_news.fn(tenant_id=1, user_id="u")
    env.outcomes["ACME"] = ConnectorResult.failed("gdelt", "x")
    worker.refresh_news.fn(tenant_id=1, user_id="u")
    assert not [k for k in env.redis.store if k.startswith("gdelt:company:")]
    assert env.polls == ["ACME", "ACME"]


def test_cache_hit_does_not_count_as_a_fresh_gdelt_success(env, monkeypatch):  # noqa: F811
    _company(env.db, "ACME")
    env.outcomes["ACME"] = _result("ACME")
    calls = []
    monkeypatch.setattr(worker, "_gdelt_success_recorded", lambda client: calls.append(1))
    worker.refresh_news.fn(tenant_id=1, user_id="u")
    worker.refresh_news.fn(tenant_id=2, user_id="u")
    assert calls == [1]                               # solo la peticion real


def test_cache_ttl_stays_below_each_cadence():
    assert worker._gdelt_company_cache_ttl("tracked") == 20 * 60   # cadencia 30 min
    assert worker._gdelt_company_cache_ttl("all") == 5 * 3600      # cadencia 6 h
    assert worker._gdelt_company_cache_ttl("otro") == 20 * 60


def test_cache_entry_roundtrip_and_ttl_written(env):  # noqa: F811
    seen = {}
    real_set = env.redis.set
    env.redis.set = lambda key, value, ex=None: (seen.update({key: ex}), real_set(key, value, ex=ex))[1]
    _company(env.db, "ACME")
    env.outcomes["ACME"] = _result("ACME")
    worker.refresh_news.fn(tenant_id=1, user_id="u", scope="all")
    (key,) = [k for k in seen if k.startswith("gdelt:company:all:")]
    assert seen[key] == 5 * 3600
    assert json.loads(env.redis.store[key])["items"][0]["title"] == "News ACME"
    hit = worker._gdelt_cache_get(env.redis, key)
    assert hit.metadata["gdelt_cache"] == "hit" and hit.items[0].ticker == "ACME"
