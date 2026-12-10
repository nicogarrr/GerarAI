"""Regla única de la sesión bursátil US (horario de Nueva York).

Una barra del día en curso solo es cierre oficial cuando la sesión US ya
terminó. La regla (zona NY, cierre 16:30, fin de semana cerrado) la usaban
``market_close_sync`` y ``propicks_price_service`` copiada a mano; aquí vive
una sola vez. ``market_close_sync`` importa de ``propicks_price_service``,
así que el módulo neutro evita el ciclo.
"""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

NY_TZ = ZoneInfo("America/New_York")
#: Una barra del día en curso solo es cierre cuando la sesión US ya terminó.
SESSION_CLOSED_AFTER = (16, 30)


def session_open(now: datetime) -> bool:
    """True mientras la sesión regular US está abierta (lunes a viernes, antes del cierre)."""
    local = now.astimezone(NY_TZ)
    if local.weekday() >= 5:
        return False
    return (local.hour, local.minute) < SESSION_CLOSED_AFTER


#: Respaldo si exchange_calendars no cubre la fecha: 09:30 a 16:00 ET.
REGULAR_OPEN = (9, 30)
REGULAR_CLOSE = (16, 0)
#: Tolerancia tras el cierre de la sesion: el cierre real llega con marca de
#: tiempo posterior. Medido por el piloto (AAPL, vie 4-dic-2026): Finnhub
#: t=16:00:00 EST y FMP timestamp=16:00:01 EST. 5 minutos es el margen
#: declarado (no medido) para impresiones tardias de la subasta de cierre.
CLOSE_GRACE_SECONDS = 300


def _session_window(day: date) -> tuple[int, int] | None:
    """(apertura, cierre) en epoch de la sesion NYSE de ``day``; None si no hay sesion.

    Usa exchange_calendars: festivos (None) y medios dias (cierre 13:00 ET).
    Fuera del rango del calendario cae al horario fijo 09:30-16:00.
    """
    from app.services.market_calendar import _calendar

    try:
        calendar = _calendar("XNYS")
        if not calendar.is_session(day.isoformat()):
            return None
        return (
            int(calendar.session_open(day.isoformat()).timestamp()),
            int(calendar.session_close(day.isoformat()).timestamp()),
        )
    except Exception:  # noqa: BLE001 - fecha fuera de rango: horario fijo
        opened = datetime(day.year, day.month, day.day, *REGULAR_OPEN, tzinfo=NY_TZ)
        closed = datetime(day.year, day.month, day.day, *REGULAR_CLOSE, tzinfo=NY_TZ)
        return int(opened.timestamp()), int(closed.timestamp())


def regular_session_date(epoch_seconds: int) -> date | None:
    """Fecha de NUEVA YORK de una operacion de la sesion regular; None si no.

    La fecha UTC no sirve: toda operacion posterior a las 19:00 ET cae en el
    dia siguiente UTC y la ventana nocturna 23/5 (dom 21:00 - vie 04:00 ET) siempre. Se acepta
    de la apertura al cierre de ESA sesion (13:00 ET en medio dia) mas
    ``CLOSE_GRACE_SECONDS``. Premarket, after-hours, overnight, fin de semana y
    festivo devuelven None: no son un cierre ni un precio de la sesion del dia,
    y quien llama no debe presentarlos como tal.
    """
    local = datetime.fromtimestamp(epoch_seconds, tz=NY_TZ)
    if local.weekday() >= 5:
        return None
    window = _session_window(local.date())
    if window is None:
        return None
    opened, closed = window
    if opened <= epoch_seconds <= closed + CLOSE_GRACE_SECONDS:
        return local.date()
    return None
