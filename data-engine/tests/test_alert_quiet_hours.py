"""Silencio nocturno: diferir la entrega externa sin perder la alerta."""

from datetime import UTC, datetime
from types import SimpleNamespace

from app.services.quiet_hours import defer_seconds


def _settings(**overrides):
    base = {
        "alert_quiet_hours_start": "23:00",
        "alert_quiet_hours_end": "08:00",
        "alert_quiet_hours_timezone": "Europe/Madrid",
    }
    base.update(overrides)
    return SimpleNamespace(**base)


# 2026-12-12 es invierno en Madrid (UTC+1): 01:00 local = 00:00 UTC.
def test_dentro_de_ventana_que_cruza_medianoche_difiere_hasta_el_fin():
    wait = defer_seconds(_settings(), "telegram", "high",
                         now=datetime(2026, 12, 12, 0, 0, tzinfo=UTC))
    assert wait == 7 * 3600  # 01:00 -> 08:00 local


def test_antes_de_medianoche_tambien_difiere():
    # 23:30 local = 22:30 UTC; fin manana 08:00 local = 8,5 h.
    wait = defer_seconds(_settings(), "push", "medium",
                         now=datetime(2026, 12, 12, 22, 30, tzinfo=UTC))
    assert wait == int(8.5 * 3600)


def test_fuera_de_ventana_no_difiere():
    # 12:00 local = 11:00 UTC.
    assert defer_seconds(_settings(), "email", "high",
                         now=datetime(2026, 12, 12, 11, 0, tzinfo=UTC)) is None


def test_ventana_diurna_sin_cruce():
    settings = _settings(alert_quiet_hours_start="14:00", alert_quiet_hours_end="16:00")
    # 15:00 local = 14:00 UTC -> espera 1 h.
    assert defer_seconds(settings, "telegram", "low",
                         now=datetime(2026, 12, 12, 14, 0, tzinfo=UTC)) == 3600
    assert defer_seconds(settings, "telegram", "low",
                         now=datetime(2026, 12, 12, 16, 0, tzinfo=UTC)) is None


def test_critical_atraviesa_e_in_app_nunca_se_difiere():
    night = datetime(2026, 12, 12, 0, 0, tzinfo=UTC)
    assert defer_seconds(_settings(), "telegram", "critical", now=night) is None
    assert defer_seconds(_settings(), "in_app", "high", now=night) is None


def test_apagado_o_invalido_nunca_bloquea():
    night = datetime(2026, 12, 12, 0, 0, tzinfo=UTC)
    assert defer_seconds(_settings(alert_quiet_hours_start=None), "telegram", "high", now=night) is None
    assert defer_seconds(_settings(alert_quiet_hours_start="25:99"), "telegram", "high", now=night) is None
    assert defer_seconds(_settings(alert_quiet_hours_end="23:00"), "telegram", "high", now=night) is None
    assert defer_seconds(_settings(alert_quiet_hours_timezone="No/Existe"),
                         "telegram", "high", now=night) is None
    assert defer_seconds(SimpleNamespace(), "telegram", "high", now=night) is None
