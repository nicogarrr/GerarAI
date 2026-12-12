"""Silencio nocturno de la entrega externa de alertas (Telegram/push/correo).

Ventana diaria configurable por despliegue (ALERT_QUIET_HOURS_START/END en
hora local ALERT_QUIET_HOURS_TIMEZONE, p. ej. 23:00-08:00 Europe/Madrid).
Apagado por defecto: sin ambas horas validas no se difiere nada.

La alerta NUNCA se pierde: el outbox la deja ``throttled`` con elegibilidad
al final de la ventana y el reconciliador del worker la envia entonces.
El canal in_app no se difiere (la alerta existe en la app al momento) y la
severidad ``critical`` atraviesa el silencio.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
EXTERNAL_CHANNELS = frozenset({"telegram", "push", "email"})
BYPASS_SEVERITIES = frozenset({"critical"})


def _parse_hhmm(value: object) -> time | None:
    if not isinstance(value, str):
        return None
    match = _HHMM.match(value.strip())
    if not match:
        return None
    return time(int(match.group(1)), int(match.group(2)))


def defer_seconds(settings, channel: str, severity: str | None,
                  now: datetime | None = None) -> int | None:
    """Segundos hasta el fin del silencio si este envio debe esperar; si no, None.

    None = enviar ya: canal interno, severidad que atraviesa, silencio no
    configurado/invalido o fuera de ventana. Config invalida nunca bloquea
    la entrega (fail-open: un typo en la env no silencia las alertas).
    """
    if channel not in EXTERNAL_CHANNELS:
        return None
    if (severity or "").lower() in BYPASS_SEVERITIES:
        return None
    start = _parse_hhmm(getattr(settings, "alert_quiet_hours_start", None))
    end = _parse_hhmm(getattr(settings, "alert_quiet_hours_end", None))
    if start is None or end is None or start == end:
        return None
    tz_name = str(getattr(settings, "alert_quiet_hours_timezone", "") or "Europe/Madrid")
    try:
        tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError):
        return None
    current = (now or datetime.now(UTC)).astimezone(tz)
    local_time = current.time()
    if start < end:
        inside = start <= local_time < end
    else:  # ventana que cruza medianoche, p. ej. 23:00-08:00
        inside = local_time >= start or local_time < end
    if not inside:
        return None
    end_at = datetime.combine(current.date(), end, tzinfo=tz)
    if end_at <= current:
        end_at += timedelta(days=1)
    return max(1, int((end_at - current).total_seconds()))
