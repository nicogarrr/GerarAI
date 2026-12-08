"""Vol targeting del Laboratorio: apalanca una serie base hacia una volatilidad objetivo y mide si el Sharpe aguanta
tras el coste de prestamo y de rotacion. Puro (sin BD ni red). Idea de dominio publico, codigo propio.

Regla (causal): el dia ``t`` el apalancamiento es ``L_t = min(max_leverage, objetivo / vol_anual(retornos[t-window:t]))``
usando SOLO sesiones anteriores. Retorno neto del dia:

    L_t * r_t  -  max(L_t - 1, 0) * prestamo_anual / 252  -  coste_rotacion * |L_t - L_{t-1}|

* Por debajo de 1x el resto es caja SIN rendimiento (igual que el motor); no se inventa interes.
* El primer apalancamiento se compara con 1x (la serie base ya esta invertida al 100 %).
* El tipo de prestamo es un SUPUESTO editable (``DEFAULT_BORROW_ANNUAL``), no un dato de mercado ni de un broker.
  ``sensibilidad_prestamo`` muestra el resultado con otros tipos para que no dependa de un solo valor.
* No afirma que apalancar mejore nada: devuelve ambos Sharpe sobre las MISMAS sesiones y su diferencia.
* Es una prueba mas: el llamador debe sumarla al contador de pruebas del DSR.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from statistics import pstdev

from app.services.strategy_lab_engine import DEFAULT_COMMISSION_BPS, DEFAULT_SLIPPAGE_BPS, TRADING_DAYS
from app.services.strategy_lab_validation import MIN_SESSIONS, annual_sharpe

DEFAULT_TARGET_VOL = 0.10
DEFAULT_WINDOW = 60
DEFAULT_MAX_LEVERAGE = 3.0
DEFAULT_BORROW_ANNUAL = 0.04  # supuesto editable, sin fuente
DEFAULT_ROTATION_COST = (DEFAULT_COMMISSION_BPS + DEFAULT_SLIPPAGE_BPS) / 10000
SENSITIVITY_BORROW = (0.0, 0.02, 0.04, 0.06)
MIN_WINDOW = 20
BASE_WARNINGS = [
    "Resultado historico: no es una prediccion ni un consejo de inversion.",
    "Tipo de prestamo y costes: supuestos editables, no datos de mercado ni de un broker.",
    "Por debajo de 1x el resto es caja sin rendimiento.",
    "Es una prueba mas: debe sumarse al contador de pruebas del DSR.",
    "La volatilidad pasada no garantiza la futura: en una crisis el apalancamiento llega tarde.",
]


def _check(name: str, value: float, low: float, high: float = math.inf, *, open_low: bool = False) -> None:
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    if not ok or value > high or (value <= low if open_low else value < low):
        raise ValueError(f"{name} fuera de rango")


def leverage_path(returns: Sequence[float], *, target_vol: float = DEFAULT_TARGET_VOL, window: int = DEFAULT_WINDOW,
                  max_leverage: float = DEFAULT_MAX_LEVERAGE) -> list[float | None]:
    """Apalancamiento de cada sesion (``None`` si la ventana previa no tiene varianza o no hay historia)."""
    path: list[float | None] = []
    for t in range(len(returns)):
        if t < window:
            path.append(None)
            continue
        vol = pstdev(returns[t - window:t]) * math.sqrt(TRADING_DAYS)
        path.append(min(max_leverage, target_vol / vol) if vol > 1e-12 else None)
    return path


def _net_series(returns: Sequence[float], levers: Sequence[float], start: int, borrow: float, cost: float
                ) -> tuple[list[float], float, float]:
    out: list[float] = []
    borrow_total = rotation_total = 0.0
    prev = 1.0
    for t, lev in zip(range(start, len(returns)), levers, strict=True):
        loan = max(lev - 1.0, 0.0) * borrow / TRADING_DAYS
        rotation = cost * abs(lev - prev)
        out.append(lev * returns[t] - loan - rotation)
        borrow_total += loan
        rotation_total += rotation
        prev = lev
    return out, borrow_total, rotation_total


def vol_target(returns: Sequence[float], *, target_vol: float = DEFAULT_TARGET_VOL, window: int = DEFAULT_WINDOW,
               max_leverage: float = DEFAULT_MAX_LEVERAGE, borrow_annual: float = DEFAULT_BORROW_ANNUAL,
               rotation_cost: float = DEFAULT_ROTATION_COST,
               sensitivity: Sequence[float] = SENSITIVITY_BORROW) -> dict:
    """Compara la serie base con la misma serie con vol targeting, sobre las mismas sesiones y neta de costes."""
    _check("target_vol", target_vol, 0.0, 1.0, open_low=True)
    _check("max_leverage", max_leverage, 1.0, 10.0)
    _check("borrow_annual", borrow_annual, 0.0, 1.0)
    _check("rotation_cost", rotation_cost, 0.0, 0.1)
    if isinstance(window, bool) or not isinstance(window, int) or window < MIN_WINDOW:
        raise ValueError(f"window debe ser un entero >= {MIN_WINDOW}")
    for rate in sensitivity:
        _check("sensibilidad", rate, 0.0, 1.0)
    if not all(math.isfinite(x) for x in returns):
        raise ValueError("Los retornos deben ser finitos")
    levers = leverage_path(returns, target_vol=target_vol, window=window, max_leverage=max_leverage)
    first = next((t for t, lev in enumerate(levers) if lev is not None), None)
    out: dict = {
        "metodo": "vol_targeting_v1", "estado": "ok",
        "supuestos": {"vol_objetivo": target_vol, "ventana": window, "apalancamiento_max": max_leverage,
                      "prestamo_anual": borrow_annual, "coste_rotacion": rotation_cost,
                      "etiqueta": "supuesto editable, no dato de mercado"},
        "n_sesiones": 0, "base": None, "vol_target": None, "apalancamiento": None, "costes_anuales": None,
        "delta_sharpe_neto": None, "sensibilidad_prestamo": [], "avisos": list(BASE_WARNINGS)}
    if first is None or len(returns) - first < MIN_SESSIONS:
        out["estado"] = "muestra_insuficiente"
        return out
    # tramo continuo desde la primera sesion con apalancamiento definido; un hueco de varianza nula se
    # rellena con el ultimo apalancamiento conocido y se cuenta en avisos
    filled: list[float] = []
    gaps = 0
    last = 1.0
    for lev in levers[first:]:
        if lev is None:
            gaps += 1
        else:
            last = lev
        filled.append(last)
    if gaps:
        out["avisos"].append(f"{gaps} sesiones con ventana previa sin varianza: se mantiene el ultimo apalancamiento.")
    base = list(returns[first:])
    base_sharpe = annual_sharpe(base)
    net, borrow_total, rotation_total = _net_series(returns, filled, first, borrow_annual, rotation_cost)
    gross, _, _ = _net_series(returns, filled, first, 0.0, 0.0)
    years = len(base) / TRADING_DAYS
    net_sharpe = annual_sharpe(net)
    out.update(
        n_sesiones=len(base),
        base={"sharpe": base_sharpe, "retorno_anual_aritmetico": sum(base) / len(base) * TRADING_DAYS,
              "vol_anual": pstdev(base) * math.sqrt(TRADING_DAYS)},
        vol_target={"sharpe_bruto": annual_sharpe(gross), "sharpe_neto": net_sharpe,
                    "retorno_anual_aritmetico": sum(net) / len(net) * TRADING_DAYS,
                    "vol_anual": pstdev(net) * math.sqrt(TRADING_DAYS)},
        apalancamiento={"media": sum(filled) / len(filled), "max": max(filled), "min": min(filled),
                        "pct_sesiones_sobre_1x": sum(1 for v in filled if v > 1.0) / len(filled)},
        costes_anuales={"prestamo": borrow_total / years, "rotacion": rotation_total / years},
        delta_sharpe_neto=net_sharpe - base_sharpe if net_sharpe is not None and base_sharpe is not None else None)
    for rate in sensitivity:
        series, _, _ = _net_series(returns, filled, first, rate, rotation_cost)
        out["sensibilidad_prestamo"].append({"prestamo_anual": rate, "sharpe_neto": annual_sharpe(series)})
    return out
