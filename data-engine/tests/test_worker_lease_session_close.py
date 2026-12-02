"""Los actores con lease cierran la sesion si acquire_job_lease falla o el lease esta retenido.

La sesion se abre ANTES del lease (``_session`` lanza si el tenant no esta
activo); sin ``db.close()`` en estas salidas la conexion del pool se filtra.
Un caso por actor: clave y TTL del lease, ``close`` exactamente una vez, sin
``release`` (no hay lease que liberar) y sin tocar el trabajo real.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.workers import dramatiq_app as worker

TENANT = 7

# (nombre, kwargs de llamada, clave del lease, ttl)
ACTORS = [
    ("refresh_market_pipeline", {}, f"refresh_market_pipeline:{TENANT}", 3000),
    ("refresh_portfolio_prices_intraday", {}, f"refresh_portfolio_prices_intraday:{TENANT}", 900),
    ("propicks_radar_scan", {}, "propicks_radar_scan", 3600),
    ("refresh_valuation_metrics", {}, f"refresh_valuation_metrics:{TENANT}", 3600),
    ("analyze_tracked_news_alert", {"alert_id": 5}, f"analyze_tracked_news_alert:{TENANT}:5", 300),
    ("dispatch_tracked_news_alerts", {}, f"dispatch_tracked_news_alerts:{TENANT}", 900),
    ("reconcile_alert_analyses", {}, f"reconcile_alert_analyses:{TENANT}", 900),
    ("refresh_macro_news", {}, f"refresh_macro_news:{TENANT}", 1800),
    ("scan_insider_watchlist", {}, f"scan_insider_watchlist:{TENANT}", 600),
    ("scan_schedule13dg_watchlist", {}, f"scan_schedule13dg_watchlist:{TENANT}", 600),
    ("scan_form144_watchlist", {}, f"scan_form144_watchlist:{TENANT}", 600),
    ("sync_investor_holdings", {}, f"sync_investor_holdings:{TENANT}", 1800),
    ("ingest_letters_corpus", {}, f"ingest_letters_corpus:{TENANT}", 3600),
    ("dispatch_insider_alerts", {}, f"dispatch_insider_alerts:{TENANT}", 900),
]
IDS = [a[0] for a in ACTORS]
# Estos actores abren la sesion y el lease DENTRO de su try externo: el fallo
# de acquire se clasifica con _handle_actor_error en vez de propagarse.
HANDLED = {
    "refresh_macro_news", "scan_insider_watchlist", "scan_schedule13dg_watchlist",
    "scan_form144_watchlist", "sync_investor_holdings", "ingest_letters_corpus",
    "dispatch_insider_alerts",
}


@pytest.fixture()
def env(monkeypatch):
    e = SimpleNamespace(db=MagicMock(), acquired=[], released=[], lease="L", boom=None, rolled=[], handled=[])
    e.db.info = {"tenant_id": TENANT}

    def acquire(key, ttl_seconds, redis_url=None):
        e.acquired.append((key, ttl_seconds))
        if e.boom is not None:
            raise e.boom
        return e.lease

    monkeypatch.setattr(worker, "_session", lambda tenant, user: e.db)
    monkeypatch.setattr(worker, "_rollback", lambda db: e.rolled.append(db))
    monkeypatch.setattr(worker, "_handle_actor_error", lambda *a, **k: e.handled.append(a) or {"status": "error"})
    monkeypatch.setattr(worker, "acquire_job_lease", acquire)
    monkeypatch.setattr(worker, "release_job_lease", lambda key, lease, redis_url=None: e.released.append(key))
    monkeypatch.setattr(worker, "_lease_redis_url", lambda: "redis://x")
    monkeypatch.setattr(worker, "_redis_client", lambda: None)
    return e


def _call(name, kwargs):
    actor = getattr(worker, name)
    return actor.fn(tenant_id=TENANT, user_id="u", **kwargs)


@pytest.mark.parametrize("name,kwargs,key,ttl", ACTORS, ids=IDS)
def test_acquire_failure_closes_the_session_exactly_once(env, name, kwargs, key, ttl):
    boom = ConnectionError("redis caido")
    env.boom = boom
    if name in HANDLED:
        assert _call(name, kwargs) == {"status": "error"}
        assert len(env.handled) == 1 and env.handled[0][0] == name and env.handled[0][1] is boom
    else:
        with pytest.raises(ConnectionError):
            _call(name, kwargs)
        assert env.handled == []
    assert env.acquired == [(key, ttl)]
    assert env.db.close.call_count == 1
    assert env.released == []


@pytest.mark.parametrize("name,kwargs,key,ttl", ACTORS, ids=IDS)
def test_held_lease_skips_and_closes_the_session_once(env, name, kwargs, key, ttl):
    env.lease = None
    out = _call(name, kwargs)
    assert out["status"] == "skipped" and out["reason"] == "lease_held"
    assert env.acquired == [(key, ttl)]
    assert env.db.close.call_count == 1
    assert env.released == [] and env.rolled == [] and env.handled == []


def test_dca_evaluation_closes_the_session_on_lease_failure_and_skip(env):
    env.boom = ConnectionError("redis caido")
    with pytest.raises(ConnectionError):
        worker._run_dca_evaluation("evaluate", TENANT, "u", review_savings=False)
    assert env.acquired == [(f"evaluate_dca_signals:{TENANT}", 1800)]
    assert env.db.close.call_count == 1 and env.released == []
    env.boom = None
    env.lease = None
    env.db.close.reset_mock()
    out = worker._run_dca_evaluation("evaluate", TENANT, "u", review_savings=False)
    assert out == {"status": "skipped", "actor": "evaluate", "reason": "lease_held"}
    assert env.db.close.call_count == 1 and env.released == []
