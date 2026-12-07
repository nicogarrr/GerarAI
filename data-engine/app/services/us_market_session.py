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


#: Sesion regular US (hora de Nueva York): 09:30 a 16:00, el final inclusivo
#: (la ultima operacion de la subasta de cierre lleva exactamente las 16:00).
REGULAR_OPEN = (9, 30)
REGULAR_CLOSE = (16, 0)


def regular_session_date(epoch_seconds: int) -> date | None:
    """Fecha de NUEVA YORK de una operacion hecha en sesion regular; None si no.

    La fecha UTC no sirve: toda operacion posterior a las 19:00 ET cae en el
    dia siguiente UTC y la sesion overnight (21:00-04:00 ET) siempre. Premarket,
    after-hours, overnight y fin de semana devuelven None: no son un cierre ni
    un precio de la sesion del dia, y quien llama no debe presentarlos como tal.
    """
    local = datetime.fromtimestamp(epoch_seconds, tz=NY_TZ)
    if local.weekday() >= 5:
        return None
    clock = (local.hour, local.minute, local.second)
    if clock < (*REGULAR_OPEN, 0) or clock > (*REGULAR_CLOSE, 0):
        return None
    return local.date()
