"""Indicadores técnicos puros sobre la serie diaria de una compañía.

Sin IO, sin proveedores, sin reloj: la entrada es la serie ya cargada de
``market_prices`` (cierres oficiales yfinance, ver ``market_close_sync``) y
cada función devuelve números o ``None``.

Veracidad (regla de la casa: avisar en vez de ocultar):

- Cada indicador exige un MÍNIMO de sesiones declarado en constantes
  públicas. Por debajo devuelve ``None``: el llamador (el cerebro) nombra
  el hueco en la respuesta en vez de dar un cálculo sobre tres puntos.
- La serie de cierres la elige ``build_snapshot``: ``adj_close`` cuando la
  fuente lo da en TODA la ventana (serie ajustada por splits/dividendos) y
  ``close`` en cualquier otro caso. Nunca se mezclan escalas dentro de la
  serie: un tramo ajustado seguido de uno sin ajustar introduce un salto de
  escala artificial que contaminaría RSI, retornos, MACD y rango.
- ``last_close`` es siempre el cierre REAL de la última sesión (lo que
  cotizó); el último valor de la serie usada viaja aparte en
  ``last_series_value`` para las comparaciones con medias y rangos.
- El volumen ausente es NULL en origen: las medias de volumen se calculan
  solo con sesiones que lo traen y exigen un mínimo; nunca se trata un NULL
  como 0 (un 0 fabricado coronaría un volumen inexistente).

Los retornos usan ventanas en SESIONES (21/63/126/252), no meses naturales:
es lo que la serie puede prometer. El rango de 52 semanas se calcula sobre
las últimas ``RANGE_52W_SESSIONS`` disponibles y el resultado declara
cuántas entraron; con un historial de 30 sesiones no es un rango anual y
quien lo muestra lo dice.

Contrato del consumidor (no se revalida aquí): la serie llega ordenada por
fecha ascendente, sin fechas duplicadas, y su frescura la declara quien la
muestra (el cerebro fecha el último cierre en la respuesta). Valores no
finitos (NaN/inf) o un último cierre no positivo: ``None`` en bloque, no un
cálculo contaminado.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

# --- Mínimos declarados (el cerebro los nombra al avisar del hueco) --------

SMA_PERIODS: tuple[int, ...] = (20, 50, 200)

RSI_PERIOD = 14
# Wilder siembra las medias con los primeros RSI_PERIOD cambios: hacen falta
# RSI_PERIOD + 1 cierres para el primer valor.
RSI_MIN_SESSIONS = RSI_PERIOD + 1

MACD_FAST = 12
MACD_SLOW = 26
MACD_SIGNAL = 9
# La línea MACD nace cuando la EMA lenta tiene semilla (MACD_SLOW cierres).
MACD_MIN_SESSIONS_LINE = MACD_SLOW
# La señal es una EMA de MACD_SIGNAL puntos de la línea: el primero llega con
# MACD_SLOW + MACD_SIGNAL - 1 cierres.
MACD_MIN_SESSIONS_SIGNAL = MACD_SLOW + MACD_SIGNAL - 1

# Ventanas de retorno en sesiones (≈ 1/3/6/12 meses bursátiles).
RETURN_WINDOWS: tuple[int, ...] = (21, 63, 126, 252)

RANGE_52W_SESSIONS = 252

VOLUME_AVG_SESSIONS = 20
# Con menos de estas sesiones con volumen real no hay media honesta.
VOLUME_MIN_SESSIONS = 5


@dataclass(frozen=True)
class PricePoint:
    """Una sesión de la serie: cierre, cierre ajustado y volumen de la fuente.

    ``adj_close``/``volume`` a ``None`` = la fuente no da el dato (nunca 0
    fabricado). ``close`` es obligatorio: una sesión sin cierre no entra en
    la serie (la guarda de ticks de ``upsert_prices`` ya la descartó).
    """

    day: date
    close: float
    adj_close: float | None = None
    volume: int | None = None


@dataclass(frozen=True)
class MacdResult:
    """MACD con sus mínimos: línea sin señal es un resultado honesto a medias."""

    line: float | None
    signal: float | None
    histogram: float | None


@dataclass(frozen=True)
class RangeResult:
    """Máximo/mínimo de cierre sobre las últimas ``sessions`` de la serie."""

    high: float
    low: float
    sessions: int


@dataclass(frozen=True)
class TechnicalSnapshot:
    """Foto técnica de una serie: números o None, con su procedencia.

    ``price_field`` declara la serie usada ("adj_close" o "close").
    """

    sessions: int
    last_date: date
    # Cierre REAL de la última sesión (lo que cotizó, no el ajustado).
    last_close: float
    # Último valor de la serie usada en los indicadores: igual que
    # ``last_close`` salvo con price_field="adj_close", donde es el ajustado.
    # Las comparaciones con medias y rangos usan ESTE valor (misma escala).
    last_series_value: float
    price_field: str
    sma: dict[int, float | None]
    rsi: float | None
    macd: MacdResult
    range_52w: RangeResult | None
    returns: dict[int, float | None]
    volume_avg: float | None
    last_volume: int | None


def _to_float(value: float | int | Decimal) -> float:
    return float(value)


def sma(values: Sequence[float], period: int) -> float | None:
    """Media simple de las últimas ``period`` sesiones; None si no llegan."""
    if period <= 0:
        raise ValueError("period debe ser positivo")
    if len(values) < period:
        return None
    window = values[-period:]
    return sum(window) / period


def _ema_series(values: Sequence[float], period: int) -> list[float | None]:
    """EMA por punto: None hasta la semilla (SMA de los primeros ``period``).

    La semilla es la media simple de los primeros ``period`` valores (la
    convención clásica); a partir de ahí, k = 2/(period+1).
    """
    if period <= 0:
        raise ValueError("period debe ser positivo")
    result: list[float | None] = [None] * len(values)
    if len(values) < period:
        return result
    seed = sum(values[:period]) / period
    result[period - 1] = seed
    k = 2.0 / (period + 1)
    prev = seed
    for index in range(period, len(values)):
        prev = values[index] * k + prev * (1.0 - k)
        result[index] = prev
    return result


def ema(values: Sequence[float], period: int) -> float | None:
    """Último valor de la EMA de ``period``; None con menos de ``period`` datos."""
    return _ema_series(values, period)[-1]


def rsi(closes: Sequence[float], period: int = RSI_PERIOD) -> float | None:
    """RSI de Wilder del último cierre; None con menos de period+1 cierres.

    Primer valor con medias simples de los ``period`` primeros cambios y
    suavizado de Wilder después. Todo subidas → 100; todo bajadas → 0; sin
    pérdidas y sin ganancias (serie plana) → None: un 50 fabricado afirmaría
    equilibrio donde solo hay ausencia de movimiento medido.
    """
    if period <= 0:
        raise ValueError("period debe ser positivo")
    if len(closes) < period + 1:
        return None
    gains: list[float] = []
    losses: list[float] = []
    for index in range(1, len(closes)):
        change = closes[index] - closes[index - 1]
        gains.append(max(change, 0.0))
        losses.append(max(-change, 0.0))
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for index in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[index]) / period
        avg_loss = (avg_loss * (period - 1) + losses[index]) / period
    if avg_loss == 0.0:
        if avg_gain == 0.0:
            return None
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - 100.0 / (1.0 + rs)


def macd(
    closes: Sequence[float],
    fast: int = MACD_FAST,
    slow: int = MACD_SLOW,
    signal: int = MACD_SIGNAL,
) -> MacdResult:
    """MACD (rápida, lenta, señal) del último cierre, con Nones por mínimo.

    Línea: EMA rápida − EMA lenta, definida desde que la lenta tiene semilla
    (``slow`` cierres). Señal: EMA de ``signal`` puntos de la línea, con
    semilla SMA: exige ``slow + signal - 1`` cierres. El histograma es línea
    − señal y solo existe con ambas.
    """
    if not (0 < fast < slow):
        raise ValueError("se exige 0 < fast < slow")
    if signal <= 0:
        raise ValueError("signal debe ser positivo")
    fast_series = _ema_series(closes, fast)
    slow_series = _ema_series(closes, slow)
    line_points: list[float] = []
    for index in range(len(closes)):
        fast_value = fast_series[index]
        slow_value = slow_series[index]
        if fast_value is None or slow_value is None:
            continue
        line_points.append(fast_value - slow_value)
    line = line_points[-1] if line_points else None
    signal_value = ema(line_points, signal) if line_points else None
    histogram = line - signal_value if line is not None and signal_value is not None else None
    return MacdResult(line=line, signal=signal_value, histogram=histogram)


def closing_range(closes: Sequence[float], sessions: int = RANGE_52W_SESSIONS) -> RangeResult | None:
    """Máx/mín de cierre sobre las últimas ``sessions``; None con serie vacía.

    ``sessions`` del resultado declara cuántas entraron de verdad: con un
    historial corto el rango no es "52 semanas" y quien lo muestra lo dice.
    """
    if sessions <= 0:
        raise ValueError("sessions debe ser positivo")
    if not closes:
        return None
    window = closes[-sessions:]
    return RangeResult(high=max(window), low=min(window), sessions=len(window))


def period_return(closes: Sequence[float], window: int) -> float | None:
    """Retorno (tanto por 1) entre el cierre de hace ``window`` sesiones y el último.

    None con menos de ``window + 1`` cierres o con un cierre base no positivo
    (un ratio sobre 0 no existe; un negativo no es un precio).
    """
    if window <= 0:
        raise ValueError("window debe ser positivo")
    if len(closes) < window + 1:
        return None
    base = closes[-1 - window]
    last = closes[-1]
    if base <= 0:
        return None
    return last / base - 1.0


def volume_average(volumes: Sequence[int | None], sessions: int = VOLUME_AVG_SESSIONS) -> float | None:
    """Media de volumen de las últimas ``sessions`` con dato real.

    Solo cuentan sesiones con volumen de la fuente (no NULL); con menos de
    ``VOLUME_MIN_SESSIONS`` así, None: una media sobre dos puntos finge una
    normalidad que la serie no sostiene.
    """
    if sessions <= 0:
        raise ValueError("sessions debe ser positivo")
    window = volumes[-sessions:]
    known = [float(value) for value in window if value is not None]
    if len(known) < VOLUME_MIN_SESSIONS:
        return None
    return sum(known) / len(known)


def _closes_of(points: Sequence[PricePoint]) -> tuple[list[float], str]:
    """Serie de cierres para indicadores + declaración de lo usado.

    ``adj_close`` solo cuando la fuente lo da en TODOS los puntos de la
    ventana; con ajuste parcial, ``close`` para toda la serie: mezclar
    escalas dentro de la serie introduce un salto artificial que contamina
    RSI, retornos, MACD y rango. Nunca se supone un ajuste: un ``adj_close``
    ausente es NULL en origen, no un 0.
    """
    adjusted = sum(1 for point in points if point.adj_close is not None)
    if adjusted == len(points):
        return [_to_float(point.adj_close) for point in points], "adj_close"
    return [_to_float(point.close) for point in points], "close"


def build_snapshot(points: Sequence[PricePoint]) -> TechnicalSnapshot | None:
    """Foto técnica completa de la serie (ordenada por fecha ascendente).

    None solo si la serie está vacía o el último cierre no es positivo: sin
    precio no hay nada que medir. Cada indicador lleva sus propios mínimos y
    cae a None por separado, así una serie de 30 sesiones da SMA20 y RSI a la
    vez que declara la SMA200 ausente.
    """
    if not points:
        return None
    closes, field = _closes_of(points)
    last = closes[-1]
    last_close = _to_float(points[-1].close)
    # Un valor no finito en cualquier punto contamina medias y suavizados en
    # cadena; un último cierre no positivo no es un precio. None en bloque.
    if (
        not all(math.isfinite(value) for value in closes)
        or not math.isfinite(last_close)
        or last <= 0
        or last_close <= 0
    ):
        return None
    return TechnicalSnapshot(
        sessions=len(points),
        last_date=points[-1].day,
        last_close=last_close,
        last_series_value=last,
        price_field=field,
        sma={period: sma(closes, period) for period in SMA_PERIODS},
        rsi=rsi(closes),
        macd=macd(closes),
        range_52w=closing_range(closes),
        returns={window: period_return(closes, window) for window in RETURN_WINDOWS},
        volume_avg=volume_average([point.volume for point in points]),
        last_volume=points[-1].volume,
    )
