"""PR 11: el job horario del escaner cripto obedece el flag (encendido por defecto, solo tenant personal)."""
from __future__ import annotations

from app.core.config import get_settings
from app.workers.scheduler import cripto_escaner_job


def test_job_encendido_por_defecto_solo_tenant_personal(monkeypatch):
    monkeypatch.delenv("CRIPTO_ESCANER_ACTIVO", raising=False)
    get_settings.cache_clear()
    assert get_settings().cripto_escaner_activo is True
    # El mercado sigue cerrado a todos: solo el tenant personal.
    assert get_settings().cripto_market_open_to_all is False
    monkeypatch.setenv("CRIPTO_ESCANER_ACTIVO", "false")
    get_settings.cache_clear()
    assert cripto_escaner_job() == {"skipped": "flag_off"}
    get_settings.cache_clear()


def test_job_encendido_encola_en_worker_alerts(monkeypatch):
    """D4: el scheduler SOLO encola; el ciclo corre en el actor de worker-alerts."""
    import app.workers.dramatiq_app as dramatiq_app

    enviado = []

    class _ActorFalso:
        actor_name = "run_cripto_escaner"

    def _coalesced_send_falso(actor, *args, **kwargs):
        enviado.append((actor, args, kwargs))
        return object()

    import app.workers.scheduler as scheduler_mod

    monkeypatch.setenv("CRIPTO_ESCANER_ACTIVO", "true")
    get_settings.cache_clear()
    monkeypatch.setattr(dramatiq_app, "run_cripto_escaner", _ActorFalso())
    monkeypatch.setattr(scheduler_mod, "coalesced_send", _coalesced_send_falso)
    try:
        assert cripto_escaner_job() == {"enqueued": True}
    finally:
        get_settings.cache_clear()
    assert len(enviado) == 1


def test_actor_clasificado_en_la_taxonomia():
    from app.workers.queue_taxonomy import ACTOR_CLASS, MANTENIMIENTO

    assert ACTOR_CLASS["run_cripto_escaner"] == MANTENIMIENTO


def test_job_suprimido_por_coalescencia_no_apila(monkeypatch):
    """Con una copia en vuelo, coalesced_send devuelve None y el job lo
    declara suprimido en vez de apilar otra copia en la cola alerts."""
    import app.workers.dramatiq_app as dramatiq_app
    import app.workers.scheduler as scheduler_mod

    monkeypatch.setenv("CRIPTO_ESCANER_ACTIVO", "true")
    get_settings.cache_clear()
    monkeypatch.setattr(dramatiq_app, "run_cripto_escaner", object())
    monkeypatch.setattr(scheduler_mod, "coalesced_send", lambda actor: None)
    try:
        assert cripto_escaner_job() == {"enqueued": False, "suppressed": True}
    finally:
        get_settings.cache_clear()
