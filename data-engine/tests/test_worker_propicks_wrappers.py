"""run_propicks_funnel, freeze_propicks_snapshot e ingest_spy_daily (happy path y error).

Sin bug encontrado: se fija el mapeo de payloads, el bootstrap idempotente
del snapshot mensual tras el run del embudo, el caso «sin snapshot» (None ->
month None/passed 0) y el error clasificado con rollback y sesion cerrada.

Run from data-engine/:
    pytest tests/test_worker_propicks_wrappers.py -v
"""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.workers import dramatiq_app as worker


@pytest.fixture()
def env(monkeypatch):
    e = SimpleNamespace(db=MagicMock(), rolled=[], handled=[])
    e.db.info = {"tenant_id": 1}

    def handle(actor, exc, **ctx):
        e.handled.append((actor, exc, ctx))
        return {"status": "error", "actor": actor, "error": {"type": type(exc).__name__}}

    monkeypatch.setattr(worker, "_session", lambda tenant, user: e.db)
    monkeypatch.setattr(worker, "_rollback", lambda db: e.rolled.append(db))
    monkeypatch.setattr(worker, "_handle_actor_error", handle)
    monkeypatch.setattr(worker, "_redis_client", lambda: None)
    e.leases = []
    monkeypatch.setattr(worker, "acquire_job_lease", lambda name, **kw: "tok")
    monkeypatch.setattr(worker, "release_job_lease",
                        lambda name, tok, **kw: e.leases.append((name, tok)))
    monkeypatch.setattr(worker, "_lease_redis_url", lambda: None)
    return e


def test_funnel_ok_bootstrap_snapshot(env, monkeypatch):
    monkeypatch.setattr(
        "app.services.propicks_funnel_service.execute_run",
        lambda db, top_n, **kw: SimpleNamespace(id=11, passed_count=7, top_n=top_n),
    )
    monkeypatch.setattr(
        "app.services.propicks_snapshot_service.freeze_monthly_snapshot",
        lambda db: SimpleNamespace(month="2026-11"),
    )

    out = worker.run_propicks_funnel.fn(tenant_id=1, user_id="u")

    assert out == {
        "actor": "run_propicks_funnel", "run_id": 11, "passed_count": 7,
        "top_n": 100, "snapshot_month": "2026-11",
    }
    env.db.close.assert_called_once_with()


def test_funnel_error_rollback_y_cierre(env, monkeypatch):
    boom = ConnectionError("proveedor")
    def fail(db, top_n, **kw):
        raise boom

    monkeypatch.setattr("app.services.propicks_funnel_service.execute_run", fail)

    out = worker.run_propicks_funnel.fn(tenant_id=1, user_id="u")

    assert out["status"] == "error"
    assert env.rolled == [env.db]
    env.db.close.assert_called_once_with()


def test_freeze_snapshot_ok(env, monkeypatch):
    monkeypatch.setattr(
        "app.services.propicks_snapshot_service.freeze_monthly_snapshot",
        lambda db: SimpleNamespace(month="2026-11", passed_count=12),
    )

    out = worker.freeze_propicks_snapshot.fn(tenant_id=1, user_id="u")

    assert out == {"actor": "freeze_propicks_snapshot", "month": "2026-11", "passed_count": 12}
    env.db.close.assert_called_once_with()


def test_freeze_snapshot_sin_fila(env, monkeypatch):
    monkeypatch.setattr(
        "app.services.propicks_snapshot_service.freeze_monthly_snapshot",
        lambda db: None,
    )

    out = worker.freeze_propicks_snapshot.fn(tenant_id=1, user_id="u")

    assert out == {"actor": "freeze_propicks_snapshot", "month": None, "passed_count": 0}


def test_spy_daily_ok_y_error(env, monkeypatch):
    monkeypatch.setattr(
        "app.services.propicks_track_record_service.ingest_spy_prices",
        lambda db: {"status": "ok", "rows": 3},
    )

    out = worker.ingest_spy_daily.fn(tenant_id=1, user_id="u")

    assert out == {"actor": "ingest_spy_daily", "status": "ok", "rows": 3}
    env.db.close.assert_called_once_with()

    boom = TimeoutError("yahoo")
    def fail(db):
        raise boom

    monkeypatch.setattr("app.services.propicks_track_record_service.ingest_spy_prices", fail)

    out = worker.ingest_spy_daily.fn(tenant_id=1, user_id="u")

    assert out["status"] == "error"
    assert env.rolled == [env.db]


def test_benchmark_etfs_ok_y_error(env, monkeypatch):
    monkeypatch.setattr(
        "app.services.benchmark_etf_ingest.ingest_benchmark_series",
        lambda db, tenant_id: {"status": "ok", "series": [], "errors": []},
    )

    out = worker.ingest_benchmark_etfs.fn(tenant_id=1, user_id="u")

    assert out == {"actor": "ingest_benchmark_etfs", "status": "ok", "series": [], "errors": []}
    env.db.close.assert_called_once_with()


def test_twelvedata_fx_ok(env, monkeypatch):
    monkeypatch.setattr(
        "app.services.twelvedata_fx_ingest.ingest_twelvedata_fx",
        lambda db, tenant_id: {"status": "ok", "series": [], "errors": []},
    )

    out = worker.ingest_twelvedata_fx.fn(tenant_id=1, user_id="u")

    assert out == {"actor": "ingest_twelvedata_fx", "status": "ok", "series": [], "errors": []}
    env.db.close.assert_called_once_with()


def test_funnel_busy_aplaza_sin_quemar_reintentos(env, monkeypatch):
    """Embudo ocupado (otro tenant/manual): reencola con deferrals+1 y
    devuelve skipped, sin Retry (que quemaba el unico reintento y, si al
    reintentar seguia ocupado, mandaba la copia a dead-letter)."""
    from app.services.propicks_funnel_service import ProPickRunBusy

    def busy(db, top_n, **kw):
        raise ProPickRunBusy("en curso")

    sent = []
    monkeypatch.setattr("app.services.propicks_funnel_service.execute_run", busy)
    monkeypatch.setattr(worker.run_propicks_funnel, "send_with_options",
                        lambda kwargs, delay: sent.append((kwargs, delay)))

    out = worker.run_propicks_funnel.fn(tenant_id=3, user_id="u3", deferrals=2)

    assert out == {"status": "skipped", "actor": "run_propicks_funnel",
                   "reason": "funnel_busy_deferred", "deferrals": 3}
    assert len(sent) == 1
    kwargs, delay = sent[0]
    assert kwargs == {"tenant_id": 3, "user_id": "u3", "deferrals": 3}
    assert worker.PROPICKS_FUNNEL_DEFER_DELAY_MS <= delay <= (
        worker.PROPICKS_FUNNEL_DEFER_DELAY_MS + worker.PROPICKS_FUNNEL_DEFER_JITTER_MS)
    assert env.rolled == []  # nada escrito: sin rollback
    env.db.close.assert_called_once_with()


def test_funnel_busy_tope_de_aplazamientos(env, monkeypatch):
    from app.services.propicks_funnel_service import ProPickRunBusy

    def busy(db, top_n, **kw):
        raise ProPickRunBusy("en curso")

    sent = []
    monkeypatch.setattr("app.services.propicks_funnel_service.execute_run", busy)
    monkeypatch.setattr(worker.run_propicks_funnel, "send_with_options",
                        lambda kwargs, delay: sent.append((kwargs, delay)))

    out = worker.run_propicks_funnel.fn(
        tenant_id=3, user_id="u3", deferrals=worker.PROPICKS_FUNNEL_MAX_DEFERRALS)

    assert out["reason"] == "funnel_busy_deferrals_exhausted"
    assert sent == []
    env.db.close.assert_called_once_with()


def test_spy_lease_global_ocupado_salta_sin_descargar(env, monkeypatch):
    """benchmark_prices es global: con el lease tomado, la copia
    duplicada se salta sin llamar a Yahoo."""
    monkeypatch.setattr(worker, "acquire_job_lease", lambda name, **kw: None)
    called = []
    monkeypatch.setattr(
        "app.services.propicks_track_record_service.ingest_spy_prices",
        lambda db: called.append(db) or {"status": "ok"})

    out = worker.ingest_spy_daily.fn(tenant_id=1, user_id="u")

    assert out == {"status": "skipped", "actor": "ingest_spy_daily",
                   "reason": "lease_held"}
    assert called == []
    env.db.close.assert_called_once_with()
