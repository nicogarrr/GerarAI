"""Simulación Monte Carlo del patrimonio con aportaciones periódicas.

Pura (sin BD, red ni LLM): recibe la serie de retornos diarios YA calculada
por el consumidor (p. ej. la cartera vía ``_portfolio_returns``) y simula
caminos GBM calibrados sobre esa serie, con aportaciones periódicas
deterministas. Idea de dominio público, código propio.

Decisiones declaradas (todas en la salida, nunca implícitas):

* La deriva es una suposición que mueve el resultado más que ninguna otra.
  ``drift="zero"`` es el defecto: compara riesgo/estructura sin regalar la
  rentabilidad histórica media. ``historical`` conserva la media muestral y
  ``rf`` fija la media al tipo sin riesgo aportado. La calibración medida se
  devuelve siempre, y la sensibilidad queda a cargo del consumidor llamando
  con cada modo (mismo patrón que ``strategy_lab_vol_target``).
* Aportación periódica FIJA por camino cada ``contribution_every`` sesiones:
  no depende del mercado (no es market timing ni DCA inteligente). Se suma al
  final del bloque de sesiones y crece con el camino desde que entra:
  ``NAV_t = G_t * (1 + Suma c/G_ti)``, con ``G_t`` el crecimiento de 1 unidad.
  Negativa (retirada) no se soporta en v1.
* Drawdown de INVERSIÓN (cash-flow neutral): se calcula sobre ``G_t``, el
  precio de una unidad, para que las aportaciones no diluyan la caída
  (medido en revisión: con aportaciones grandes el drawdown del patrimonio
  bruto desaparecía pese a la misma serie de mercado). Con aportaciones se
  devuelve ADEMÁS ``wealth_drawdown_percentiles``, el drawdown del
  patrimonio bruto con las entradas de caja, con nombre distinto.
  ``prob_bust`` usa siempre el drawdown de inversión.
* El NAV inicial es 1,0 y cuenta como pico: un camino que empieza bajando sí
  registra drawdown (misma corrección que quantstats/montecarlo/analytics.py).
* Semilla EXPLÍCITA y devuelta: mismo seed + mismas entradas = misma salida.
* Fail-closed: entradas fuera de dominio (|retorno| > 1000 % diario, serie
  corta, no finita) o resultado intermedio/final no finito devuelven
  ``sin datos`` con motivo; nunca una cifra NaN con estado disponible.

No es una predicción ni una recomendación personalizada: es una distribución
de escenarios bajo supuestos declarados. El aviso viaja en ``warnings``.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

import numpy as np

TRADING_DAYS = 252
MIN_SESSIONS = 126  # mismo mínimo que filtered_hmm en market_regime_quant
MAX_PATHS = 100_000
MAX_HORIZON_DAYS = 25 * TRADING_DAYS
MAX_CELLS = 5_000_000  # caminos x pasos: acota memoria (~40 MB de float64)
DEFAULT_PATHS = 10_000
CONTRIBUTION_EVERY = 21  # un mes de mercado, aproximación declarada
MAX_ABS_RETURN = 10.0  # 1000 % diario: por encima, la entrada no es de mercado

DRIFT_MODES = ("zero", "historical", "rf")

NOTICE_ES = (
    "Simulación Monte Carlo bajo supuestos declarados: no es una predicción "
    "ni una recomendación personalizada ni consejo de inversión."
)

BASE_WARNINGS = [
    NOTICE_ES,
    "Los retornos pasados no garantizan los futuros: la volatilidad y la deriva se calibran con la serie aportada.",
    "GBM supone retornos lognormales independientes: no reproduce colas gordas, clusters de volatilidad ni crisis correladas.",
    "La aportación periódica es fija y no depende del mercado; las retiradas no están soportadas en esta versión.",
    "La deriva es la suposición que más mueve el resultado: compara los modos zero/historical/rf antes de leer una probabilidad.",
]


def _check_int(name: str, value: object, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} debe ser un entero en [{low}, {high}]")
    return value


def _check_finite(name: str, value: object, low: float, high: float, *, open_low: bool = False) -> float:
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    if not ok or value > high or (value <= low if open_low else value < low):
        raise ValueError(f"{name} fuera de rango")
    return float(value)


def _clean_returns(returns: Sequence[float]) -> np.ndarray | None:
    """Serie como array finito y acotado; None si no cumple el dominio."""
    arr = np.asarray(list(returns), dtype=float)
    if arr.ndim != 1 or arr.size < MIN_SESSIONS:
        return None
    if not np.isfinite(arr).all():
        return None
    # Un retorno <= -100 % anula el patrimonio y rompe el logaritmo; uno de
    # más de +1000 % diario no es un dato de mercado plausible para este
    # modelo y desborda la exponencial. Fuera de dominio: sin datos.
    if (arr <= -1.0).any() or (np.abs(arr) > MAX_ABS_RETURN).any():
        return None
    return arr


def _calibrate(log_r: np.ndarray, drift: str, rf_annual: float) -> tuple[float, float, str | None]:
    """(mu, sigma) por sesión según el modo de deriva; aviso si sigma es nula."""
    # Media y desviación típica MUESTRAL (ddof=1) de los log-retornos; no es
    # la estimación de máxima verosimilitud gaussiana (que usa ddof=0).
    sigma = float(np.std(log_r, ddof=1))
    note = None
    if drift == "historical":
        mu = float(np.mean(log_r))
    elif drift == "zero":
        mu = 0.0
    else:  # rf
        mu = math.log1p(rf_annual) / TRADING_DAYS
    if sigma <= 0.0:
        sigma = 0.0
        note = "Volatilidad muestral nula: los caminos son deterministas."
    return mu, sigma, note


def _drawdown_pct(nav: np.ndarray) -> np.ndarray:
    """Max drawdown por camino con el NAV inicial 1,0 como primer pico."""
    with_baseline = np.hstack([np.ones((nav.shape[0], 1)), nav])
    running_max = np.maximum.accumulate(with_baseline, axis=1)
    # inf/inf en entradas desbordadas: lo detecta el chequeo de finitud del
    # llamador (fail-closed), no hace falta el RuntimeWarning aquí.
    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        return (with_baseline / running_max - 1.0).min(axis=1)


def simulate_equity(
    returns: Sequence[float],
    *,
    horizon_days: int = TRADING_DAYS,
    paths: int = DEFAULT_PATHS,
    seed: int,
    drift: str = "zero",
    rf_annual: float = 0.0,
    contribution_amount: float = 0.0,
    contribution_every: int = CONTRIBUTION_EVERY,
    goal_multiple: float | None = None,
    bust_drawdown: float | None = None,
) -> dict[str, Any]:
    """Distribución del patrimonio a ``horizon_days`` con aportaciones fijas.

    ``goal_multiple``: umbral de objetivo sobre el NAV inicial (1,5 = +50 %).
    ``bust_drawdown``: umbral de drawdown DE INVERSIÓN en tanto por uno
    negativo (-0,25 = caída del 25 % desde el pico del precio de la unidad).
    Devuelve ``status`` ``disponible`` o ``sin datos`` con ``reason``.
    """
    horizon_days = _check_int("horizon_days", horizon_days, 1, MAX_HORIZON_DAYS)
    paths = _check_int("paths", paths, 100, MAX_PATHS)
    seed = _check_int("seed", seed, 0, 2**32 - 1)
    if paths * horizon_days > MAX_CELLS:
        raise ValueError(f"paths x horizon_days supera {MAX_CELLS}")
    if drift not in DRIFT_MODES:
        raise ValueError(f"drift debe ser uno de {DRIFT_MODES}")
    rf_annual = _check_finite("rf_annual", rf_annual, -0.5, 1.0)
    contribution_amount = _check_finite("contribution_amount", contribution_amount, 0.0, 1e12)
    # Independiente del horizonte: con aportación 0 (o un intervalo mayor que
    # el horizonte) simplemente no hay eventos de aportación.
    contribution_every = _check_int("contribution_every", contribution_every, 1, MAX_HORIZON_DAYS)
    if goal_multiple is not None:
        goal_multiple = _check_finite("goal_multiple", goal_multiple, 0.0, 1e6, open_low=True)
    if bust_drawdown is not None:
        bust_drawdown = _check_finite("bust_drawdown", bust_drawdown, -1.0, 0.0, open_low=True)

    arr = _clean_returns(returns)
    if arr is None:
        return {
            "status": "sin datos",
            "reason": (
                f"serie de retornos insuficiente o fuera de dominio "
                f"(mínimo {MIN_SESSIONS} sesiones finitas, retornos en (-100 %, +1000 %] diario)"
            ),
            "min_sessions": MIN_SESSIONS,
            "warnings": list(BASE_WARNINGS),
        }

    log_r = np.log1p(arr)
    mu, sigma, calib_note = _calibrate(log_r, drift, rf_annual)

    rng = np.random.default_rng(seed)
    shocks = rng.normal(mu, sigma, size=(paths, horizon_days)) if sigma > 0.0 else np.full((paths, horizon_days), mu)
    # El desbordamiento se detecta en el chequeo de finitud posterior
    # (fail-closed), no hace falta el RuntimeWarning de numpy aquí.
    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        growth = np.exp(np.cumsum(shocks, axis=1))
    events = (
        [t for t in range(1, horizon_days + 1) if t % contribution_every == 0]
        if contribution_amount > 0.0
        else []
    )
    total_contributed = 0.0
    if events:
        # Cada aportación hecha en la sesión t_i vale c * G_t / G_{t_i} en t
        # (crece con el camino desde que entra): NAV_t = G_t * (1 + Suma c/G_{t_i}).
        idx = [t - 1 for t in events]
        factor = np.zeros((paths, horizon_days))
        factor[:, idx] = contribution_amount / growth[:, idx]
        factor = np.cumsum(factor, axis=1)
        nav = growth * (1.0 + factor)
        total_contributed = round(contribution_amount * len(events), 6)
    else:
        nav = growth

    terminal = nav[:, -1]
    invested_dd = _drawdown_pct(growth)
    wealth_dd = _drawdown_pct(nav) if events else None

    if not (
        np.isfinite(terminal).all()
        and np.isfinite(invested_dd).all()
        and (wealth_dd is None or np.isfinite(wealth_dd).all())
    ):
        return {
            "status": "sin datos",
            "reason": "la simulación produjo valores no finitos con estas entradas; no se muestra ninguna cifra",
            "warnings": list(BASE_WARNINGS),
        }

    percentiles = (5, 25, 50, 75, 95)
    result: dict[str, Any] = {
        "status": "disponible",
        "horizon_days": horizon_days,
        "horizon_years": round(horizon_days / TRADING_DAYS, 4),
        "paths": paths,
        "seed": seed,
        "drift": drift,
        "rf_annual": rf_annual if drift == "rf" else None,
        "contribution_amount": contribution_amount,
        "contribution_every_sessions": contribution_every,
        "total_contributed": total_contributed,
        "calibration": {
            "sessions": int(arr.size),
            "mu_annual": round(float(mu * TRADING_DAYS), 6),
            "sigma_annual": round(float(sigma * math.sqrt(TRADING_DAYS)), 6),
        },
        "terminal_percentiles": {
            f"p{p}": round(float(v), 6) for p, v in zip(percentiles, np.percentile(terminal, percentiles))
        },
        # Drawdown de INVERSIÓN (cash-flow neutral): sobre el precio de la
        # unidad G_t, para que las aportaciones no diluyan la caída.
        "invested_drawdown_percentiles": {
            f"p{p}": round(float(v), 6) for p, v in zip(percentiles, np.percentile(invested_dd, percentiles))
        },
        "goal_multiple": goal_multiple,
        "prob_goal": round(float(np.mean(terminal >= goal_multiple)), 6) if goal_multiple is not None else None,
        "bust_drawdown": bust_drawdown,
        "prob_bust": round(float(np.mean(invested_dd <= bust_drawdown)), 6) if bust_drawdown is not None else None,
        "assumptions": [
            "GBM calibrado con la media y la desviación típica muestral (ddof=1) de los log-retornos aportados.",
            f"Deriva: modo «{drift}» (la media histórica solo se conserva con «historical»).",
            f"Aportación fija de {contribution_amount:g} cada {contribution_every} sesiones; NAV inicial 1,0; sin retiradas.",
            "El drawdown de inversión es neutral a las aportaciones; el del patrimonio bruto va aparte cuando las hay.",
            "Horizonte en sesiones de mercado (252 por año).",
        ],
        "warnings": list(BASE_WARNINGS),
    }
    if wealth_dd is not None:
        result["wealth_drawdown_percentiles"] = {
            f"p{p}": round(float(v), 6) for p, v in zip(percentiles, np.percentile(wealth_dd, percentiles))
        }
    if calib_note:
        result["warnings"].append(calib_note)
    return result
