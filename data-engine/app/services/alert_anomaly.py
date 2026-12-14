"""Puntuacion de anomalia para alertas de precio. Puro.

Una alerta por umbral dice QUE se cruzo; esto dice CUAN raro es el
movimiento de hoy frente a la distribucion propia del valor (z robusto
mediana/MAD sobre variaciones diarias, percentil del valor absoluto).
Severidad declarada sin calibrar: |z| >= 2 destacado, >= 3,5 extremo.
Con menos de 20 sesiones no se puntua: se declara, no se inventa.
No suprime ni crea alertas: prioriza las que ya dispararon.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from statistics import median

MIN_SESSIONS = 20
Z_DESTACADO = 2.0
Z_EXTREMO = 3.5


def daily_changes_pct(closes: Sequence[float]) -> list[float]:
    """Variaciones % entre cierres consecutivos (orden cronologico)."""
    out: list[float] = []
    for previous, current in zip(closes, closes[1:]):
        if previous and math.isfinite(previous) and math.isfinite(current) and previous > 0:
            out.append((current / previous - 1.0) * 100.0)
    return out


def score_move(today_pct: float, history_pct: Sequence[float]) -> dict:
    """Anomalia del movimiento de hoy vs su historico (sin incluir hoy)."""
    history = [float(v) for v in history_pct if math.isfinite(float(v))]
    if len(history) < MIN_SESSIONS or not math.isfinite(today_pct):
        return {
            "available": False,
            "sessions": len(history),
            "reason": f"historico insuficiente (minimo {MIN_SESSIONS} sesiones)",
            "severity": None, "z_robust": None, "percentile_abs": None,
        }
    center = median(history)
    mad = median([abs(value - center) for value in history])
    z = None
    if mad > 0:
        z = (today_pct - center) / (1.4826 * mad)
    abs_today = abs(today_pct)
    percentile_abs = 100.0 * sum(1 for v in history if abs(v) <= abs_today) / len(history)
    if z is not None and abs(z) >= Z_EXTREMO:
        severity = "extremo"
    elif z is not None and abs(z) >= Z_DESTACADO:
        severity = "destacado"
    else:
        severity = "normal"
    return {
        "available": True,
        "sessions": len(history),
        "today_pct": round(float(today_pct), 4),
        "median_pct": round(center, 4),
        "z_robust": round(z, 3) if z is not None else None,
        "percentile_abs": round(percentile_abs, 1),
        "severity": severity,
        "method": "z_robusto_mediana_mad_umbrales_sin_calibrar",
    }
