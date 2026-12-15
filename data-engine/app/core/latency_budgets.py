"""Presupuestos de latencia por ruta (P5): p95 medido contra un limite declarado.

Hasta ahora la latencia solo se observaba (resumen periodico de
``pool_probe`` y aviso de peticion lenta >= 5 s): ninguna ruta tenia un
presupuesto contra el que declarar incumplimiento, asi que una ruta a
4,9 s sostenida era invisible y una de chat a 30 s parecia igual de
"lenta" que una de lectura. Este modulo declara el presupuesto p95 por
prefijo de plantilla de ruta y evalua muestras contra el.

Reglas (las de la casa): sin muestras el estado es ``no_data`` con
percentiles ``None``, nunca cero; el presupuesto no inventa una
medicion, solo clasifica la que hay. Los limites son de observabilidad
(alerta en el resumen), no cortan peticiones.
"""
from __future__ import annotations

import math
from collections.abc import Iterable

# Presupuesto p95 en ms por prefijo de plantilla (sin metodo). El orden
# importa: gana el prefijo mas largo que case. Lecturas de panel y
# listados deben responder en ~2 s; busqueda/comparador admiten mas;
# chat/Cerebro es generacion, su presupuesto es de otro orden y no debe
# tapar el de las lecturas. El resto cae en el defecto de 5 s, que es
# el umbral historico de "peticion lenta" de pool_probe.
_BUDGETS_MS: tuple[tuple[str, float], ...] = (
    # Salud: sonda de orquestación; si tarda >1 s p95 algo va mal aunque
    # responda «ok». El detalle de fuentes es lectura local/Redis.
    ("/api/health", 1_000.0),
    ("/api/data-sources", 2_000.0),
    ("/api/data-health", 2_000.0),
    ("/api/portfolio", 2_500.0),
    ("/api/watchlist", 2_500.0),
    ("/api/markets", 2_500.0),
    ("/api/search", 3_000.0),
    ("/api/research", 4_000.0),
    # Rutas del incidente de CPU (2026-12-15): sin presupuesto propio
    # caían en el defecto de 5 s y su incumplimiento no se distinguía
    # del de cualquier lectura. La bandeja/campana sirven de la
    # proyección cacheada (huella ~54 ms): 2,5 s p95. Recomendaciones
    # es lote de hasta 60 con presupuesto de cliente de 30 s: 10 s p95
    # declara el frío sin tapar el resto. Screener real es lectura
    # cacheada/fechada: 4 s. (DCA no lleva prefijo propio: su backtest
    # cuelga de dca-signals y marcaría breach siempre; la lista ya cae
    # en el presupuesto de /api/watchlist.)
    ("/api/alerts", 2_500.0),
    ("/api/recommendations", 10_000.0),
    ("/api/screeners", 4_000.0),
    ("/api/chat", 30_000.0),
    ("/api/brain", 30_000.0),
)
DEFAULT_BUDGET_MS = 5_000.0


def budget_for_route(template: str) -> float:
    """Presupuesto p95 (ms) de una plantilla de ruta, con o sin metodo."""
    path = template.split(" ", 1)[-1] if " " in template else template
    best: tuple[int, float] | None = None
    for prefix, budget in _BUDGETS_MS:
        # Frontera de segmento (P12): «/api/portfolio» no debe casar con
        # «/api/portfolios-x» ni «/api/chat» con «/api/chatbot»; el
        # prefijo casa exacto o seguido de «/» o de parámetro «{...}».
        if not path.startswith(prefix):
            continue
        rest = path[len(prefix):]
        if rest and rest[0] not in "/{":
            continue
        if best is None or len(prefix) > best[0]:
            best = (len(prefix), budget)
    return best[1] if best else DEFAULT_BUDGET_MS


def _nearest_rank(ordered: list[float], pct: float) -> float:
    rank = max(1, math.ceil(pct / 100.0 * len(ordered)))
    return ordered[rank - 1]


def evaluate_latency(samples_ms: Iterable[float], budget_ms: float) -> dict:
    """Clasifica muestras (ms) contra el presupuesto p95.

    ``status``: ``ok`` (p95 <= presupuesto), ``breach`` (p95 por encima)
    o ``no_data`` (sin muestras: percentiles None, nunca cero).
    ``over_budget_pct`` es la fraccion medida de muestras por encima
    del presupuesto, no una proyeccion.
    """
    samples = sorted(float(s) for s in samples_ms if s is not None and s >= 0)
    if not samples:
        return {
            "status": "no_data",
            "n": 0,
            "p50_ms": None,
            "p95_ms": None,
            "budget_ms": budget_ms,
            "over_budget_pct": None,
        }
    p95 = _nearest_rank(samples, 95)
    over = sum(1 for s in samples if s > budget_ms)
    return {
        "status": "breach" if p95 > budget_ms else "ok",
        "n": len(samples),
        "p50_ms": round(_nearest_rank(samples, 50), 1),
        "p95_ms": round(p95, 1),
        "budget_ms": budget_ms,
        "over_budget_pct": round(100.0 * over / len(samples), 2),
    }
