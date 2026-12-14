"""Comparación de estrategias por riesgo, rentabilidad y consistencia.

Lee los veredictos persistidos (último por estrategia) y los ordena SIN
declarar ganadora: una estrategia sin métricas va al final con el motivo, y
el orden por Sharpe se acompaña siempre de volatilidad, drawdown, retorno y
consistencia (% de meses positivos) para que el riesgo no quede escondido
tras un solo número. Solo lectura; nada se recalcula.
"""
from __future__ import annotations

from typing import Any


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def compare_verdicts(verdicts: list[dict]) -> dict:
    """``verdicts``: filas como las de GET /verdicts, más reciente primero."""
    latest: dict[str, dict] = {}
    for row in verdicts:
        latest.setdefault(str(row.get("estrategia")), row)
    filas = []
    for nombre, row in latest.items():
        lote = row.get("lote") if isinstance(row.get("lote"), dict) else {}
        m = lote.get("metricas") if isinstance(lote.get("metricas"), dict) else {}
        filas.append({
            "estrategia": nombre,
            "veredicto": row.get("veredicto"),
            "as_of": row.get("as_of"),
            "sharpe": _num(m.get("sharpe")),
            "retorno_anual": _num(m.get("retorno_anual_aritmetico")),
            "vol_anual": _num(m.get("vol_anual")),
            "dd_max": _num(m.get("dd_max")),
            "meses_positivos_pct": _num(m.get("meses_positivos_pct")),
            "peor_mes": _num(m.get("peor_mes")),
            "sesiones": m.get("n") if isinstance(m.get("n"), int) else None,
            "delta_sharpe_vs_benchmark": _num(lote.get("delta_sharpe_vs_benchmark")),
            "rotacion_anual": _num(lote.get("rotacion_anual")),
            "estabilidad_tramos": (
                {
                    "fraccion_positiva": _num(est.get("fraccion_positiva")),
                    "peor_sharpe": _num(est.get("peor_sharpe")),
                    "segmentos": len(est["segmentos"]) if isinstance(est.get("segmentos"), list) else 0,
                }
                if isinstance((est := lote.get("estabilidad_tramos")), dict)
                else None
            ),
            "sin_metricas": not m,
        })
    filas.sort(key=lambda f: (f["sharpe"] is None, -(f["sharpe"] or 0.0), f["estrategia"]))
    return {
        "estrategias": filas,
        "orden": "Sharpe descendente; sin métricas al final. No es una recomendación.",
        "avisos": [
            "Comparación descriptiva sobre la ventana de exploración de cada veredicto; "
            "ventanas distintas no son directamente comparables.",
            "La consistencia (% de meses positivos) solo existe en veredictos generados "
            "tras añadirla; en los anteriores es N/D, nunca 0.",
        ],
    }
