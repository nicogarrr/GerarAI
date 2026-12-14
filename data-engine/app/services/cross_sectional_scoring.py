"""Scoring transversal robusto para screener y comparador. Puro.

Percentil empirico y z robusto (mediana/MAD, winsorizado a +-3) por metrica
sobre el universo observado. Reglas de honestidad:

* Sin imputacion: quien no tiene dato no puntua en esa metrica; el compuesto
  declara cuantas metricas entraron (cobertura) y exige un minimo.
* Direccion explicita por metrica (``higher``/``lower`` mejor); sin direccion
  declarada la metrica no entra en el compuesto.
* Muestra minima: con menos de ``MIN_SAMPLE`` observaciones el percentil es
  ruido y se devuelve None con motivo, no una cifra disfrazada.
* El z robusto usa MAD escalado (1,4826) y se winsoriza: un atipico extremo
  no aplasta al resto como haria la desviacion tipica clasica.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from statistics import median

MIN_SAMPLE = 5
Z_CAP = 3.0
DIRECTIONS = ("higher", "lower")


def _finite(values: Sequence[float | None]) -> list[float]:
    return [float(v) for v in values if v is not None and math.isfinite(float(v))]


def percentile_rank(value: float, universe: Sequence[float | None]) -> float | None:
    """Percentil 0-100 de ``value`` en el universo (empates: rango medio)."""
    sample = sorted(_finite(universe))
    if len(sample) < MIN_SAMPLE or not math.isfinite(value):
        return None
    below = sum(1 for item in sample if item < value)
    equal = sum(1 for item in sample if item == value)
    return 100.0 * (below + 0.5 * equal) / len(sample)


def robust_z(value: float, universe: Sequence[float | None]) -> float | None:
    """z = (x - mediana) / (1,4826 * MAD), winsorizado a +-Z_CAP."""
    sample = _finite(universe)
    if len(sample) < MIN_SAMPLE or not math.isfinite(value):
        return None
    center = median(sample)
    mad = median([abs(item - center) for item in sample])
    if mad <= 0:
        # MAD nulo: mas de la mitad comparte el mismo valor; el z no es
        # definible sin inventar escala.
        return None
    z = (value - center) / (1.4826 * mad)
    return max(-Z_CAP, min(Z_CAP, z))


def directional_percentile(
    value: float | None, universe: Sequence[float | None], direction: str
) -> float | None:
    """Percentil orientado: 100 = mejor segun la direccion declarada."""
    if value is None or direction not in DIRECTIONS:
        return None
    raw = percentile_rank(value, universe)
    if raw is None:
        return None
    return raw if direction == "higher" else 100.0 - raw


def composite_scores(
    rows: Sequence[Mapping[str, float | None]],
    directions: Mapping[str, str],
    *,
    min_coverage: float = 0.5,
) -> list[dict]:
    """Compuesto 0-100 por fila: media de percentiles orientados disponibles.

    ``rows``: una fila por empresa, metrica -> valor o None. Devuelve por
    fila {score, coverage, scored_metrics, total_metrics, percentiles} con
    score None si la cobertura < ``min_coverage`` o ninguna metrica puntua.
    """
    metrics = [m for m, d in directions.items() if d in DIRECTIONS]
    universes = {metric: [row.get(metric) for row in rows] for metric in metrics}
    out: list[dict] = []
    for row in rows:
        percentiles: dict[str, float] = {}
        for metric in metrics:
            pct = directional_percentile(row.get(metric), universes[metric], directions[metric])
            if pct is not None:
                percentiles[metric] = round(pct, 2)
        coverage = len(percentiles) / len(metrics) if metrics else 0.0
        score = (
            round(sum(percentiles.values()) / len(percentiles), 2)
            if percentiles and coverage >= min_coverage
            else None
        )
        out.append(
            {
                "score": score,
                "coverage": round(coverage, 4),
                "scored_metrics": len(percentiles),
                "total_metrics": len(metrics),
                "percentiles": percentiles,
            }
        )
    return out
