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
