"""Planificacion patrimonial Monte Carlo por objetivo. Puro y determinista.

Simulacion mensual lognormal con semilla fija: mismos supuestos, mismo
resultado (reproducible y auditable). Aportaciones a fin de mes, como la
proyeccion determinista de ``savings_projection`` con la que contrasta.

Honestidad: mu/sigma son HIPOTESIS declaradas del llamador, no una
estimacion de mercado; la probabilidad de objetivo es condicional a esas
hipotesis y al modelo lognormal (sin colas gruesas ni cambios de regimen).
Sin impuestos ni costes salvo ``annual_fee`` declarado. Percentiles en
nominal y en dinero de hoy (deflactado por la inflacion supuesta).
"""
from __future__ import annotations

import math
import random
from statistics import quantiles

MAX_PATHS = 20000
DEFAULT_PATHS = 2000
DEFAULT_SEED = 20261214


def _validate(monthly: float, years: int, mu: float, sigma: float,
              inflation: float, initial: float, paths: int) -> None:
    if isinstance(years, bool) or not isinstance(years, int) or not 1 <= years <= 80:
        raise ValueError("years debe ser entero entre 1 y 80")
    for name, value, low, high in (
        ("monthly", monthly, 0, 1_000_000), ("initial", initial, 0, 1e12),
        ("mu", mu, -0.99, 1), ("sigma", sigma, 0, 2), ("inflation", inflation, -0.99, 1),
    ):
        if isinstance(value, bool) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError(f"{name} fuera de rango finito soportado")
    if not 100 <= paths <= MAX_PATHS:
        raise ValueError(f"paths entre 100 y {MAX_PATHS}")


def _terminal_values(*, monthly: float, years: int, mu: float, sigma: float,
                     initial: float, paths: int, seed: int,
                     annual_fee: float, contribution_growth: float) -> list[float]:
    months = years * 12
    # Lognormal mensual: E[retorno anual] = mu, vol anual = sigma.
    drift = math.log1p(mu) / 12 - (sigma * sigma) / 24
    vol_m = sigma / math.sqrt(12)
    fee_m = math.log1p(-annual_fee) / 12 if annual_fee else 0.0
    rng = random.Random(seed)
    terminals: list[float] = []
    for _ in range(paths):
        balance = initial
        contribution = monthly
        for month in range(months):
            if month and month % 12 == 0:
                contribution *= 1.0 + contribution_growth
            balance *= math.exp(drift + fee_m + vol_m * rng.gauss(0.0, 1.0))
            balance += contribution
        terminals.append(balance)
    return terminals


def _percentiles(values: list[float]) -> dict[str, float]:
    cuts = quantiles(values, n=100, method="inclusive")
    return {
        "p10": round(cuts[9], 2), "p25": round(cuts[24], 2),
        "p50": round(cuts[49], 2), "p75": round(cuts[74], 2),
        "p90": round(cuts[89], 2),
    }


def wealth_montecarlo(*, monthly: float, years: int, mu: float = 0.05,
                      sigma: float = 0.15, inflation: float = 0.02,
                      initial: float = 0.0, goal: float | None = None,
                      paths: int = DEFAULT_PATHS, seed: int = DEFAULT_SEED,
                      annual_fee: float = 0.0,
                      contribution_growth: float = 0.0) -> dict:
    """Percentiles terminales y, si hay objetivo, probabilidad y faltante.

    ``goal`` en dinero de hoy: se compara contra el terminal deflactado.
    ``required_monthly_for_goal``: aportacion que alcanza el objetivo con
    probabilidad >= 50 % usando los MISMOS sorteos (numeros aleatorios
    comunes: la funcion es monotona y la biseccion es exacta en la muestra).
    """
    _validate(monthly, years, mu, sigma, inflation, initial, paths)
    if goal is not None and (not math.isfinite(goal) or goal <= 0):
        raise ValueError("goal debe ser positivo y finito")
    if not 0 <= annual_fee < 1 or not -0.5 <= contribution_growth <= 1:
        raise ValueError("annual_fee/contribution_growth fuera de rango")
    terminals = _terminal_values(
        monthly=monthly, years=years, mu=mu, sigma=sigma, initial=initial,
        paths=paths, seed=seed, annual_fee=annual_fee,
        contribution_growth=contribution_growth,
    )
    deflator = (1.0 + inflation) ** years
    real = [value / deflator for value in terminals]
    contributed = initial + sum(
        monthly * (1.0 + contribution_growth) ** year for year in range(years)
    ) * 12
    out: dict = {
        "method": "montecarlo_lognormal_mensual_semilla_fija",
        "paths": paths, "seed": seed, "years": years,
        "assumptions": {
            "mu_annual": mu, "sigma_annual": sigma, "inflation_annual": inflation,
            "annual_fee": annual_fee, "contribution_growth_annual": contribution_growth,
            "initial_capital": initial, "monthly_contribution": monthly,
        },
        "contributed": round(contributed, 2),
        "terminal_nominal": _percentiles(terminals),
        "terminal_today_money": _percentiles(real),
        "goal_today_money": goal,
        "goal_probability": None,
        "expected_shortfall_today_money": None,
        "required_monthly_for_goal_p50": None,
        "warnings": [
            "Hipotesis declaradas, no estimacion de mercado ni promesa.",
            "Modelo lognormal sin colas gruesas ni cambios de regimen.",
            "Sin impuestos; costes solo si annual_fee > 0.",
        ],
    }
    if goal is not None:
        hits = sum(1 for value in real if value >= goal)
        out["goal_probability"] = round(hits / paths, 4)
        shortfalls = [goal - value for value in real if value < goal]
        out["expected_shortfall_today_money"] = (
            round(sum(shortfalls) / len(shortfalls), 2) if shortfalls else 0.0
        )
        out["required_monthly_for_goal_p50"] = _required_monthly(
            goal=goal, years=years, mu=mu, sigma=sigma, inflation=inflation,
            initial=initial, paths=min(paths, 1000), seed=seed, annual_fee=annual_fee,
            contribution_growth=contribution_growth,
        )
    return out


def _required_monthly(*, goal: float, years: int, mu: float, sigma: float,
                      inflation: float, initial: float, paths: int, seed: int,
                      annual_fee: float, contribution_growth: float) -> float | None:
    def median_real(monthly: float) -> float:
        terminals = _terminal_values(
            monthly=monthly, years=years, mu=mu, sigma=sigma, initial=initial,
            paths=paths, seed=seed, annual_fee=annual_fee,
            contribution_growth=contribution_growth,
        )
        return quantiles(terminals, n=2, method="inclusive")[0] / (1.0 + inflation) ** years

    if median_real(0.0) >= goal:
        return 0.0
    low, high = 0.0, 1_000_000.0
    if median_real(high) < goal:
        return None
    for _ in range(30):
        mid = (low + high) / 2
        if median_real(mid) >= goal:
            high = mid
        else:
            low = mid
    return round(high, 2)
