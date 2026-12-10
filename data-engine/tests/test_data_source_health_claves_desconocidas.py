"""Registro de salud: una clave no catalogada deja constancia (antes no-op silencioso)."""
from __future__ import annotations

import logging

from app.services.data_source_health import DataSourceHealthRegistry


def test_record_success_clave_desconocida_avisa(caplog):
    reg = DataSourceHealthRegistry()
    with caplog.at_level(logging.WARNING, logger="app.services.data_source_health"):
        reg.record_success("fuente_inexistente", 12.0)
    assert "fuente_inexistente" in caplog.text and "record_success" in caplog.text


def test_record_failure_clave_desconocida_avisa(caplog):
    reg = DataSourceHealthRegistry()
    with caplog.at_level(logging.WARNING, logger="app.services.data_source_health"):
        reg.record_failure("fuente_inexistente", "boom")
    assert "fuente_inexistente" in caplog.text and "record_failure" in caplog.text


def test_clave_catalogada_no_avisa(caplog):
    reg = DataSourceHealthRegistry()
    catalogada = next(iter(reg.sources))
    with caplog.at_level(logging.WARNING, logger="app.services.data_source_health"):
        reg.record_success(catalogada, 5.0)
        reg.record_failure(catalogada, "boom")
    assert caplog.text == ""
    # y sigue registrando como antes: el exito deja respuesta, el fallo cuenta
    st = reg.sources[catalogada]
    assert st.response_time_ms == 5.0 and st.consecutive_failures == 1
