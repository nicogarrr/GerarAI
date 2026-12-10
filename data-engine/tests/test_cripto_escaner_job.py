"""PR 11: el job horario del escaner cripto obedece el flag (apagado por defecto)."""
from __future__ import annotations

from app.core.config import get_settings
from app.workers.scheduler import cripto_escaner_job


def test_job_apagado_por_defecto_no_sondea():
    get_settings.cache_clear()
    assert get_settings().cripto_escaner_activo is False
    assert cripto_escaner_job() == {"skipped": "flag_off"}
