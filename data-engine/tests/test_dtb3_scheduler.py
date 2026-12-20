"""DTB3 diaria programada: sin ella el panel del Strategy Lab no corre.

Antes la serie solo entraba si alguien encolaba a mano el actor de ETFs
con clave BYOK de Tiingo; en produccion estaban los 8 ETF y faltaba DTB3,
asi que Estrategia no podia mostrar ninguna auditoria. FRED es publico
sin clave y el dato es global: un solo encolado diario (enqueue_once),
como SPY.
"""

from __future__ import annotations

from app.workers import dramatiq_app
from app.workers import scheduler as sched
from app.workers.queue_taxonomy import ACTOR_CLASS, INGESTA


def test_scheduler_registra_dtb3_diaria_con_enqueue_once(monkeypatch):
    seen = {}
    orig = sched._register

    def spy(scheduler, func, trigger, *, job_id, **kw):
        orig(scheduler, func, trigger, job_id=job_id, **kw)
        seen[job_id] = (trigger, dict(kw), func)

    monkeypatch.setattr(sched, "_register", spy)
    sched.build_scheduler(background=True)
    trigger, kwargs, func = seen["dtb3_benchmark_daily"]
    assert trigger == "cron"
    assert kwargs["day_of_week"] == "mon-fri"
    assert (kwargs["hour"], kwargs["minute"]) == (22, 45)
    assert func.func is sched.enqueue_once
    assert func.args == (dramatiq_app.ingest_dtb3_daily,)


def test_actor_dtb3_en_externa_y_taxonomia():
    assert dramatiq_app.ingest_dtb3_daily.queue_name == "externa"
    assert ACTOR_CLASS["ingest_dtb3_daily"] == INGESTA


def test_scheduler_registra_etfs_diarios_y_lote_diario_con_catchup(monkeypatch):
    # Regresion 2026-12-20: series hasta el 7 dic y sin veredicto. Los
    # 7 ETF no tenian cron (solo carga manual BYOK) y el lote semanal
    # exigia un flag que nace a 0, asi que nada se actualizaba solo.
    seen = {}
    orig = sched._register

    def spy(scheduler, func, trigger, *, job_id, **kw):
        orig(scheduler, func, trigger, job_id=job_id, **kw)
        seen[job_id] = (trigger, dict(kw), func)

    monkeypatch.setattr(sched, "_register", spy)
    sched.build_scheduler(background=True)
    trigger, kwargs, func = seen["benchmark_etfs_daily"]
    assert trigger == "cron"
    assert kwargs["day_of_week"] == "mon-fri"
    assert (kwargs["hour"], kwargs["minute"]) == (22, 50)
    assert func is sched.enqueue_benchmark_etfs_daily
    # Regresion 2026-12-20 (re-test): con el lote semanal de los martes,
    # desplegar en domingo dejaba Estrategia sin veredicto hasta el
    # martes aunque las series ya estuvieran en BD. Diario tras las
    # ingestas (22:40/22:45/22:50) y catch-up al arrancar.
    from datetime import UTC, datetime, timedelta

    trigger, kwargs, func = seen["strategy_lab_daily"]
    assert trigger == "cron" and kwargs["day_of_week"] == "mon-fri"
    assert (kwargs["hour"], kwargs["minute"]) == (23, 15)
    assert func is sched.enqueue_strategy_lab
    arranque = kwargs["next_run_time"]
    assert datetime.now(UTC) < arranque <= datetime.now(UTC) + timedelta(minutes=10)


def test_enqueue_etfs_solo_tenants_con_clave_tiingo(monkeypatch):
    sent = []
    monkeypatch.setattr(sched, "tenant_contexts", lambda: [(7, "u7"), (8, "u8")])
    monkeypatch.setattr(
        sched, "coalesced_send",
        lambda actor, tenant_id, user_id: sent.append((actor.actor_name, tenant_id)) or type(
            "M", (), {"message_id": "m1"})(),
    )
    import app.core.database as database
    import app.services.benchmark_etf_ingest as ingest

    class _Ctx:
        def __enter__(self):
            return object()

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(database, "SessionLocal", lambda: _Ctx())
    monkeypatch.setattr(ingest, "tenants_con_clave_tiingo", lambda db: [7])
    out = sched.enqueue_benchmark_etfs_daily()
    assert sent == [("ingest_benchmark_etfs", 7)]
    assert out["sin_clave_tiingo"] == [8]
    assert [q["tenant_id"] for q in out["queued"]] == [7]
    # Sin clave en ningun tenant: un solo encolado para el respaldo Yahoo.
    sent.clear()
    monkeypatch.setattr(ingest, "tenants_con_clave_tiingo", lambda db: [])
    out = sched.enqueue_benchmark_etfs_daily()
    assert sent == [("ingest_benchmark_etfs", 7)]
    assert [q["tenant_id"] for q in out["queued"]] == [7]


def test_enqueue_lote_diario_sin_flag_encola(monkeypatch):
    monkeypatch.delenv("CAVAAI_ENABLE_STRATEGY_LAB", raising=False)
    monkeypatch.setattr(sched, "enqueue_for_all_tenants",
                        lambda actor: {"actor": actor.actor_name, "queued": [1]})
    assert sched.enqueue_strategy_lab()["queued"] == [1]
