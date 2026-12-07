"""Volumen relativo y movimiento de precio de un emisor, sobre sus propias sesiones cerradas.

Servicio PURO: recibe filas diarias (fecha, cierre, volumen), sin base de datos.

Contrato (todo declarado, nada inventado):
- Solo sesiones CERRADAS: se excluyen las filas con fecha >= ``today`` (fecha de
  mercado del llamante, p. ej. America/New_York). Un volumen del dia en curso es
  parcial y daria un ratio falsamente bajo.
- Volumen relativo = volumen de la ultima sesion cerrada / MEDIANA de las
  ``WINDOW`` (20) sesiones anteriores con volumen > 0. Mediana, no media.
- Con menos de ``MIN_SESSIONS`` (10) sesiones previas validas: N/D con motivo.
- Una fecha con filas contradictorias (volumen o cierre distintos) se descarta
  entera: no se elige una al azar.
- Umbral "alto": percentil ``PERCENTILE`` (90, rango mas cercano) de los ratios
  historicos DEL PROPIO emisor (hasta ``HISTORY`` sesiones, con >=
  ``MIN_RATIOS_FOR_P90`` ratios); sin historial suficiente no hay umbral y la
  clasificacion es None. Nunca se compara entre emisores.
- Sin senal de compra ni de venta: ``kind`` solo describe si el movimiento del
  dia vino con volumen alto o sin el.
- Mismo concepto de liquidez que ``propicks_radar_quality`` (mediana de
  cierre x volumen de 20 sesiones): ``median_dollar_volume`` lo expone sobre las
  mismas sesiones previas, sin duplicar su filtro de unidades (esa unidad la
  garantiza el llamante: filas del mismo emisor y misma divisa).
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from statistics import median
from typing import Literal

WINDOW = 20
MIN_SESSIONS = 10
PERCENTILE = 90
HISTORY = 250
MIN_RATIOS_FOR_P90 = 60


@dataclass(frozen=True)
class Row:
    day: date
    close: float | None
    volume: float | None


@dataclass(frozen=True)
class RelativeVolume:
    status: Literal["ok", "nd"]
    reason: str | None = None
    last_date: date | None = None
    volume: float | None = None
    median_prior_volume: float | None = None
    ratio: float | None = None
    sessions_used: int = 0
    window_start: date | None = None
    window_end: date | None = None
    median_dollar_volume: float | None = None
    change_pct: float | None = None
    ratio_p90: float | None = None
    abs_change_p90: float | None = None
    high_volume: bool | None = None
    kind: Literal["movimiento_con_volumen", "movimiento_sin_volumen", "normal"] | None = None


def _num(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _clean_sessions(rows: Iterable[Row], today: date) -> list[tuple[date, float | None, float]]:
    """(fecha, cierre, volumen>0) por sesion cerrada, ordenadas; fechas contradictorias fuera."""
    by_day: dict[date, set[tuple[float | None, float | None]]] = {}
    for row in rows:
        if row.day >= today:
            continue
        close, volume = _num(row.close), _num(row.volume)
        if close is not None and close <= 0:
            close = None
        by_day.setdefault(row.day, set()).add((close, volume))
    sessions: list[tuple[date, float | None, float]] = []
    for day in sorted(by_day):
        values = by_day[day]
        if len(values) != 1:
            continue
        close, volume = next(iter(values))
        if volume is None or volume <= 0:
            continue
        sessions.append((day, close, volume))
    return sessions


def _percentile(values: list[float], pct: int) -> float:
    """Percentil por rango mas cercano (sin interpolar): reproducible a mano."""
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return ordered[rank - 1]


def _change_pct(prev_close: float | None, close: float | None) -> float | None:
    if prev_close is None or close is None:
        return None
    return (close / prev_close - 1) * 100


def relative_volume(rows: Iterable[Row], *, today: date) -> RelativeVolume:
    sessions = _clean_sessions(rows, today)
    if len(sessions) < MIN_SESSIONS + 1:
        return RelativeVolume(status="nd", reason="pocas_sesiones", sessions_used=max(0, len(sessions) - 1))
    last_day, last_close, last_volume = sessions[-1]
    prior = sessions[-1 - WINDOW : -1]
    prior_volumes = [v for _, _, v in prior]
    med = median(prior_volumes)
    ratio = last_volume / med
    dollars = [c * v for _, c, v in prior if c is not None]
    prev_close = sessions[-2][1]
    change = _change_pct(prev_close, last_close)

    # Historico propio: ratio y |variacion| de cada sesion anterior a la ultima.
    ratios: list[float] = []
    moves: list[float] = []
    start = max(WINDOW, len(sessions) - 1 - HISTORY)
    for i in range(start, len(sessions) - 1):
        base = [v for _, _, v in sessions[i - WINDOW : i]]
        ratios.append(sessions[i][2] / median(base))
        step = _change_pct(sessions[i - 1][1], sessions[i][1])
        if step is not None:
            moves.append(abs(step))
    ratio_p90 = _percentile(ratios, PERCENTILE) if len(ratios) >= MIN_RATIOS_FOR_P90 else None
    move_p90 = _percentile(moves, PERCENTILE) if len(moves) >= MIN_RATIOS_FOR_P90 else None
    high = ratio >= ratio_p90 if ratio_p90 is not None else None
    kind = None
    if high is not None and move_p90 is not None and change is not None:
        if abs(change) >= move_p90:
            kind = "movimiento_con_volumen" if high else "movimiento_sin_volumen"
        else:
            kind = "normal"
    return RelativeVolume(
        status="ok",
        last_date=last_day,
        volume=last_volume,
        median_prior_volume=med,
        ratio=ratio,
        sessions_used=len(prior),
        window_start=prior[0][0],
        window_end=prior[-1][0],
        median_dollar_volume=median(dollars) if len(dollars) == len(prior) else None,
        change_pct=change,
        ratio_p90=ratio_p90,
        abs_change_p90=move_p90,
        high_volume=high,
        kind=kind,
    )
