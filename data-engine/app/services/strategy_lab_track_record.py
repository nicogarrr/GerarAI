"""Track record bruto y neto lado a lado de una corrida de ``run_strategy``. Puro: sin BD ni red.

Solo reordena y etiqueta lo que el motor ya midio (bruto, neto, benchmark, costes, rotacion, coste de
equilibrio). No recalcula metricas ni inventa datos: lo que falta sale ``None`` con su motivo. Las
etiquetas estan en espanol para la UI.
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

METRICAS: tuple[tuple[str, str, str], ...] = (
    ("retorno_total", "Retorno total", "pct"),
    ("cagr", "Retorno anual compuesto", "pct"),
    ("volatilidad_anual", "Volatilidad anual", "pct"),
    ("sharpe_anual", "Sharpe anual", "ratio"),
    ("max_drawdown", "Caída máxima", "pct"),
)
NO_MEDIDO_SUPERVIVENCIA = "Sesgo de supervivencia del universo: NO_MEDIDO."
NO_MEDIDO_IGUAL_RIESGO = (
    "Benchmark SPY a igual riesgo: NO_MEDIDO en esta corrida. El benchmark de la tabla no está ajustado por riesgo."
)
AVISO_SUPUESTO = "Los costes son un supuesto editable, no un dato de mercado."


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _fila(clave: str, etiqueta: str, unidad: str, bruto: Mapping | None, neto: Mapping | None,
          bench: Mapping | None) -> dict[str, Any]:
    b = _num(bruto.get(clave)) if bruto else None
    n = _num(neto.get(clave)) if neto else None
    return {"clave": clave, "etiqueta": etiqueta, "unidad": unidad, "bruto": b, "neto": n,
            "diferencia": (n - b) if b is not None and n is not None else None,
            "benchmark": _num(bench.get(clave)) if bench else None}


def comparar_bruto_neto(resultado: Mapping[str, Any], *,
                        benchmark_igual_riesgo: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Tabla bruto/neto de un resultado de ``run_strategy``.

    ``benchmark_igual_riesgo``: metricas de SPY escalado al mismo riesgo, si la corrida las midio.
    Sin ellas se declara NO_MEDIDO: el benchmark mostrado es comprar y mantener.
    """
    avisos = list(resultado.get("avisos") or [])
    bruto, neto = resultado.get("bruto"), resultado.get("neto")
    sup = resultado.get("supuestos") or {}
    com, slip = _num(sup.get("comision_bps")), _num(sup.get("slippage_bps"))
    coste_lado = (com + slip) if com is not None and slip is not None else None
    equilibrio = _num(resultado.get("coste_equilibrio_bp_lado"))
    out: dict[str, Any] = {
        "estado": "ok" if bruto and neto else "sin_datos",
        "plantilla": resultado.get("plantilla"),
        "inicio": resultado.get("inicio"),
        "fin": resultado.get("fin"),
        "filas": [_fila(k, e, u, bruto, neto, resultado.get("benchmark")) for k, e, u in METRICAS],
        "costes": {
            "coste_lado_bp": coste_lado,
            "coste_equilibrio_bp_lado": equilibrio,
            # Positivo: el coste supuesto queda por debajo del de equilibrio (aun hay margen).
            "margen_bp_lado": (equilibrio - coste_lado) if equilibrio is not None and coste_lado is not None else None,
            "rotacion_anual": _num(resultado.get("rotacion_anual")),
            "costes_totales": _num(resultado.get("costes_totales")),
            "operaciones": resultado.get("operaciones"),
        },
        "benchmark_igual_riesgo": None,
        "avisos": avisos,
    }
    if out["estado"] == "sin_datos":
        out["avisos"].append("Sin resultado bruto y neto: no hay comparación que mostrar.")
    if benchmark_igual_riesgo:
        out["benchmark_igual_riesgo"] = {k: _num(benchmark_igual_riesgo.get(k)) for k, _, _ in METRICAS}
    else:
        out["avisos"].append(NO_MEDIDO_IGUAL_RIESGO)
    if equilibrio is None:
        out["avisos"].append("Coste de equilibrio no definido para esta corrida.")
    if coste_lado is not None:
        out["avisos"].append(AVISO_SUPUESTO)
    out["avisos"].append(NO_MEDIDO_SUPERVIVENCIA)
    return out
