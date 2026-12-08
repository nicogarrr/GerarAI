"""Valorador Monte Carlo de opciones (educativo, no es un precio de mercado).

V0 = e^{-rT} * media(payoff) bajo GBM neutral al riesgo con dividendo continuo.
El error estandar baja como 1/sqrt(N). Puro: sin red, sin LLM, sin estado.
Las europeas se comprueban contra Black-Scholes (options_education). Asiatica
aritmetica y barrera usan monitorizacion DISCRETA en los pasos pedidos; no hay
formula cerrada comparable aqui (y la barrera discreta difiere de la continua).
"""
from __future__ import annotations

from dataclasses import dataclass
from math import exp, isfinite, sqrt
from typing import Literal

import numpy as np

from app.services.options_education import Inputs

MAX_PATHS = 200_000
MAX_STEPS = 366
MAX_CELLS = 5_000_000  # caminos x pasos: acota memoria (~40 MB de float64)
Z95 = 1.96
NOTICE = "Educativo, no precio de mercado."
ASIAN_NOTICE = NOTICE + " Promedio aritmetico discreto: solo los precios de los pasos simulados, no un promedio continuo."
BARRIER_NOTICE = NOTICE + " Barrera con monitorizacion discreta (solo en los pasos simulados), sin rebate."


@dataclass(frozen=True)
class MCResult:
    price: float
    std_error: float
    ci_low: float
    ci_high: float
    paths: int
    seed: int
    notice: str = NOTICE


def _int(name: str, value: object, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer in [{low}, {high}]")
    return value


def _check(paths: object, steps: object, seed: object, antithetic: bool) -> tuple[int, int, int]:
    # Al menos 2 unidades independientes (parejas si hay antiteticas): con 1 no hay SE.
    p = _int("paths", paths, 4 if antithetic else 2, MAX_PATHS)
    n = _int("steps", steps, 1, MAX_STEPS)
    s = _int("seed", seed, 0, 2**32 - 1)
    if antithetic and p % 2:
        raise ValueError("paths must be even with antithetic variates")
    if p * n > MAX_CELLS:
        raise ValueError(f"paths x steps exceeds {MAX_CELLS}")
    return p, n, s


def _simulate(x: Inputs, steps: int, paths: int, seed: int, antithetic: bool) -> np.ndarray:
    """Matriz (paths, steps) de precios en t = k*T/steps, k = 1..steps (GBM exacto)."""
    rng = np.random.default_rng(seed)
    half = paths // 2 if antithetic else paths
    z = rng.standard_normal((half, steps))
    if antithetic:
        z = np.concatenate([z, -z])  # filas i y i+half son pareja antitetica
    dt = x.years / steps
    drift = (x.rate - x.dividend_yield - 0.5 * x.volatility**2) * dt
    incr = drift + x.volatility * sqrt(dt) * z
    return x.spot * np.exp(np.cumsum(incr, axis=1))


def _result(payoff: np.ndarray, x: Inputs, paths: int, seed: int, antithetic: bool,
            notice: str = NOTICE) -> MCResult:
    disc = exp(-x.rate * x.years)
    if antithetic:
        half = paths // 2
        unit = 0.5 * (payoff[:half] + payoff[half:])  # medias por pareja: independientes
    else:
        unit = payoff
    n = unit.shape[0]
    price = float(disc * unit.mean())
    se = float(disc * unit.std(ddof=1) / sqrt(n))
    return MCResult(price, se, price - Z95 * se, price + Z95 * se, paths, seed, notice)


def _vanilla(kind: str, terminal: np.ndarray, strike: float) -> np.ndarray:
    raw = terminal - strike if kind == "call" else strike - terminal
    return np.maximum(raw, 0.0)


def mc_european(x: Inputs, *, paths: int = 20_000, seed: int = 12345,
                antithetic: bool = True) -> MCResult:
    p, _, s = _check(paths, 1, seed, antithetic)
    sim = _simulate(x, 1, p, s, antithetic)
    return _result(_vanilla(x.kind, sim[:, -1], x.strike), x, p, s, antithetic)


def mc_asian(x: Inputs, *, steps: int = 52, paths: int = 20_000, seed: int = 12345,
             antithetic: bool = True) -> MCResult:
    """Asiatica aritmetica de promedio (strike fijo) sobre los `steps` precios."""
    p, n, s = _check(paths, steps, seed, antithetic)
    sim = _simulate(x, n, p, s, antithetic)
    return _result(_vanilla(x.kind, sim.mean(axis=1), x.strike), x, p, s, antithetic, ASIAN_NOTICE)


def mc_barrier(x: Inputs, *, barrier: float, barrier_type: Literal["up", "down"],
               knock: Literal["in", "out"], steps: int = 52, paths: int = 20_000,
               seed: int = 12345, antithetic: bool = True) -> MCResult:
    """Barrera discreta (sin rebate). 'up' exige barrera > spot; 'down', barrera < spot."""
    if barrier_type not in ("up", "down"):
        raise ValueError("barrier_type must be up or down")
    if knock not in ("in", "out"):
        raise ValueError("knock must be in or out")
    if not isinstance(barrier, (int, float)) or isinstance(barrier, bool) \
            or not isfinite(barrier) or barrier <= 0:
        raise ValueError("barrier must be a positive finite number")
    if (barrier_type == "up" and barrier <= x.spot) or (barrier_type == "down" and barrier >= x.spot):
        raise ValueError("barrier already breached at inception")
    p, n, s = _check(paths, steps, seed, antithetic)
    sim = _simulate(x, n, p, s, antithetic)
    hit = (sim >= barrier).any(axis=1) if barrier_type == "up" else (sim <= barrier).any(axis=1)
    alive = hit if knock == "in" else ~hit
    payoff = np.where(alive, _vanilla(x.kind, sim[:, -1], x.strike), 0.0)
    return _result(payoff, x, p, s, antithetic, BARRIER_NOTICE)
