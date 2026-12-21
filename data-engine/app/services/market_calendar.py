"""¿Abre la bolsa ese día? Calendarios oficiales de Madrid, Nueva York y Londres.

No cambia el scheduler ni la cadencia de ningún job: solo responde, por ticker,
si su bolsa abre ese día (lo usan la pasada diaria de DCA y las alertas de
precio para no evaluar en días sin sesión). Usa ``exchange_calendars``
(Apache-2.0, Python puro), que publica los festivos y sesiones de cada bolsa:
Viernes Santo, Lunes de Pascua y 26 de diciembre en Madrid y Londres, los bank
holidays británicos, Acción de Gracias o el 4 de julio en Nueva York, etc.

Rango cubierto: desde 2000 hasta dos años después del año en curso. Fuera de
él, o con una bolsa desconocida, se lanza ``ValueError`` en vez de adivinar.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from functools import lru_cache
from typing import Any

import exchange_calendars

# Códigos ISO 10383 (MIC) admitidos: Bolsa de Madrid, NYSE y London Stock Exchange.
SUPPORTED_EXCHANGES: frozenset[str] = frozenset({"XMAD", "XNYS", "XLON"})
CALENDAR_START = date(2000, 1, 1)


@lru_cache(maxsize=len(SUPPORTED_EXCHANGES))
def _calendar(code: str) -> Any:
    end = date(date.today().year + 2, 12, 31)
    return exchange_calendars.get_calendar(code, start=CALENDAR_START.isoformat(), end=end.isoformat())


def is_market_open_day(exchange: str, day: date) -> bool:
    """True si ``exchange`` (XMAD, XNYS o XLON) tiene sesión el día ``day``.

    Fines de semana y festivos de esa bolsa dan False. Un ``datetime`` cuenta
    por su fecha (sin conversión de zona: la fecha ya es la del mercado).
    """
    code = (exchange or "").strip().upper()
    if code not in SUPPORTED_EXCHANGES:
        raise ValueError(
            f"Bolsa no soportada: {exchange!r} (admitidas: {', '.join(sorted(SUPPORTED_EXCHANGES))})"
        )
    session = date(day.year, day.month, day.day)
    calendar = _calendar(code)
    first = calendar.first_session.date()
    last = calendar.last_session.date()
    if session < CALENDAR_START or session > date(last.year, 12, 31) or session < date(first.year, 1, 1):
        raise ValueError(f"Fecha fuera del calendario de {code}: {session.isoformat()}")
    return bool(calendar.is_session(session.isoformat()))


def market_session_dates(exchange: str, start: date, end: date) -> list[date]:
    """Fechas de sesión (inclusive), sin estimar días fuera del calendario."""
    code = (exchange or "").strip().upper()
    if code not in SUPPORTED_EXCHANGES:
        raise ValueError(f"Bolsa no soportada: {exchange!r}")
    calendar = _calendar(code)
    last_session = calendar.last_session.date()
    if start < CALENDAR_START or end > date(last_session.year, 12, 31) or start > end:
        raise ValueError(f"Intervalo fuera del calendario de {code}: {start.isoformat()} a {end.isoformat()}")
    # La librería no acepta extremos antes/después de sus primeras/últimas sesiones,
    # aunque estén dentro del rango civil (por ejemplo el 1 de enero).
    first = max(start, calendar.first_session.date())
    last = min(end, last_session)
    if first > last:
        return []
    return [day.date() for day in calendar.sessions_in_range(first.isoformat(), last.isoformat())]


# Sufijo del ticker (estilo Yahoo) -> bolsa. Sin sufijo, un ticker de EE. UU.
# (AAPL, BRK-B) va con el calendario de la NYSE (mismo que NASDAQ).
_SUFFIX_EXCHANGES: dict[str, str] = {"MC": "XMAD", "L": "XLON"}
_US_TICKER = re.compile(r"^[A-Z]{1,5}(-[A-Z])?$")


def exchange_for_ticker(ticker: str | None) -> str | None:
    """MIC de la bolsa del ticker (.MC -> XMAD, .L -> XLON, sin sufijo -> XNYS).

    ``None`` cuando no se sabe (otro sufijo, índices ``^``, divisas ``=X``,
    cripto ``BTC-USD``...): quien llama se comporta como siempre.
    """
    symbol = (ticker or "").strip().upper()
    if not symbol:
        return None
    if "." in symbol:
        return _SUFFIX_EXCHANGES.get(symbol.rsplit(".", 1)[1])
    return "XNYS" if _US_TICKER.match(symbol) else None


def _as_utc(value: Any) -> datetime:
    """Timestamp del calendario (pandas o datetime) en UTC."""
    dt = value.to_pydatetime() if hasattr(value, "to_pydatetime") else value
    if not isinstance(dt, datetime):
        raise ValueError(f"Marca de sesión no reconocible: {value!r}")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def session_bounds(exchange: str, day: date) -> tuple[datetime, datetime] | None:
    """Apertura y cierre UTC de la sesión, o None si la bolsa no abre.

    Festivo y fin de semana devuelven None. Un medio día devuelve el cierre
    real del calendario (13:00 ET en la NYSE el día después de Acción de
    Gracias), no el cierre ordinario de las 16:00. Fuera de rango o con una
    bolsa desconocida lanza ``ValueError``, igual que ``is_market_open_day``.
    """
    code = (exchange or "").strip().upper()
    session = date(day.year, day.month, day.day)
    if not is_market_open_day(code, session):
        return None
    calendar = _calendar(code)
    opened = calendar.session_open(session.isoformat())
    closed = calendar.session_close(session.isoformat())
    return _as_utc(opened), _as_utc(closed)


def ticker_market_closed(ticker: str | None, day: date) -> bool:
    """True solo si la bolsa del ticker es conocida y ese día no tiene sesión.

    Bolsa desconocida o fecha fuera del calendario: False (se evalúa como hoy).
    """
    exchange = exchange_for_ticker(ticker)
    if exchange is None:
        return False
    try:
        return not is_market_open_day(exchange, day)
    except ValueError:
        return False
