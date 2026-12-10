"""Indicadores tecnicos para el escaner cripto (PR 5-6): funciones puras.

Regla de veracidad: sin datos suficientes el indicador es None, nunca un
numero inventado con poca historia. Los calculos son la definicion estandar
de libro (RSI de Wilder con suavizado de Wilder, SMA y EMA clasicas); los
bordes estan pineados en tests con casos calculables a mano.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

Real = int | float | Decimal

# Periodos DECLARADOS (diseno del escaner, no medidos): RSI 14 y medias 20/50
# sobre velas de 1 h; volumen relativo = ultimas 24 h contra la media de 7 dias.
RSI_PERIODOS = 14
MEDIA_CORTA = 20
MEDIA_LARGA = 50
VENTANA_VOLUMEN_HORAS = 24
VENTANA_VOLUMEN_REFERENCIA_HORAS = 168  # 7 dias


def _floats(valores: Sequence[Real]) -> list[float]:
    return [float(v) for v in valores]


def sma(valores: Sequence[Real], periodos: int) -> float | None:
    """Media simple de los ultimos ``periodos``; None si no llegan los datos."""
    if periodos < 1 or len(valores) < periodos:
        return None
    xs = _floats(valores)[-periodos:]
    return sum(xs) / periodos


def ema(valores: Sequence[Real], periodos: int) -> float | None:
    """EMA clasica (k = 2/(n+1)) sembrada con la SMA de los primeros n valores.

    None si no llegan los datos. La semilla SMA es la convencion estandar: con
    historia larga la EMA converge al mismo valor siembres como siembres.
    """
    if periodos < 1 or len(valores) < periodos:
        return None
    xs = _floats(valores)
    k = 2 / (periodos + 1)
    e = sum(xs[:periodos]) / periodos
    for x in xs[periodos:]:
        e = x * k + e * (1 - k)
    return e


def rsi(cierres: Sequence[Real], periodos: int = RSI_PERIODOS) -> float | None:
    """RSI de Wilder: medias de ganancias/perdidas con suavizado de Wilder.

    Necesita ``periodos + 1`` cierres; con menos, None. Sin perdidas en todo el
    periodo el RSI es 100 por definicion (division por cero en la formula).
    """
    if periodos < 1 or len(cierres) < periodos + 1:
        return None
    xs = _floats(cierres)
    diffs = [xs[i] - xs[i - 1] for i in range(1, len(xs))]
    gan = sum(max(d, 0.0) for d in diffs[:periodos]) / periodos
    per = sum(max(-d, 0.0) for d in diffs[:periodos]) / periodos
    for d in diffs[periodos:]:
        gan = (gan * (periodos - 1) + max(d, 0.0)) / periodos
        per = (per * (periodos - 1) + max(-d, 0.0)) / periodos
    if per == 0:
        return 100.0
    rs = gan / per
    return 100 - 100 / (1 + rs)


def volumen_relativo(volumenes_1h: Sequence[Real]) -> float | None:
    """Volumen de las ultimas 24 h / media del volumen 24 h de los 7 dias previos.

    Necesita 24 + 168 velas horarias; con menos, None. Si la referencia es 0
    (semana sin volumen) no hay ratio definido: None.
    """
    necesarias = VENTANA_VOLUMEN_HORAS + VENTANA_VOLUMEN_REFERENCIA_HORAS
    if len(volumenes_1h) < necesarias:
        return None
    xs = _floats(volumenes_1h)[-necesarias:]
    reciente = sum(xs[-VENTANA_VOLUMEN_HORAS:])
    referencia = sum(xs[: VENTANA_VOLUMEN_REFERENCIA_HORAS]) / (
        VENTANA_VOLUMEN_REFERENCIA_HORAS // VENTANA_VOLUMEN_HORAS
    )
    if referencia == 0:
        return None
    return reciente / referencia
