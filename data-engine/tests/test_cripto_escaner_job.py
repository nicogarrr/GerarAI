"""PR 11: el job horario del escaner cripto obedece el flag (apagado por defecto)."""
from __future__ import annotations

from app.core.config import get_settings
from app.workers.scheduler import cripto_escaner_job


def test_job_apagado_por_defecto_no_sondea():
    get_settings.cache_clear()
    assert get_settings().cripto_escaner_activo is False
    assert cripto_escaner_job() == {"skipped": "flag_off"}


def test_job_encendido_encola_en_worker_alerts(monkeypatch):
    """D4: el scheduler SOLO encola; el ciclo corre en el actor de worker-alerts."""
    import app.workers.dramatiq_app as dramatiq_app

    enviado = []

    class _ActorFalso:
        def send(self, *args, **kwargs):
            enviado.append((args, kwargs))

    monkeypatch.setenv("CRIPTO_ESCANER_ACTIVO", "true")
    get_settings.cache_clear()
    monkeypatch.setattr(dramatiq_app, "run_cripto_escaner", _ActorFalso())
    try:
        assert cripto_escaner_job() == {"enqueued": True}
    finally:
        get_settings.cache_clear()
    assert len(enviado) == 1


def test_actor_clasificado_en_la_taxonomia():
    from app.workers.queue_taxonomy import ACTOR_CLASS, MANTENIMIENTO

    assert ACTOR_CLASS["run_cripto_escaner"] == MANTENIMIENTO
