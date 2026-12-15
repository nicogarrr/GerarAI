"""Descomposicion factorial (PCA) y escenarios de estres de la cartera. Puro.

Sobre la covarianza anualizada ya estimada (Ledoit-Wolf, ver
``risk_matrix.py``) se derivan, sin datos nuevos:

* Factores principales: autovalores/autovectores de la covarianza. La cuota
  de varianza de cada factor dice cuantas apuestas independientes reales
  tiene la cartera (``effective_bets`` = 1/sum(cuota^2) sobre la varianza
  explicada por la cartera, no sobre posiciones).
* Exposicion de la cartera a cada factor: ``w . (sqrt(lambda) * v)``; su
  cuadrado suma la varianza de la cartera (Euler/PCA), asi que la cuota de
  varianza por factor es exacta, no una aproximacion.
* Escenarios de estres deterministas y declarados: choque del factor
  principal a -1 y -2 sigmas anuales, correlaciones llevadas a 1 (sin
  diversificacion), volatilidad x1,5 y x2, y caida uniforme del -10 % /
  -20 % de las posiciones incluidas. Cada escenario da el impacto en
  rentabilidad de la subcartera incluida y por posicion; no es una
  prediccion ni una probabilidad.
* VaR y ES (expected shortfall) parametricos normales (95/99, 1 dia y
  1 mes) con la contribucion del VaR por posicion. El VaR/ES historico ya
  vive en portfolio_intelligence; este es el contraste parametrico y se
  rotula como tal (supone normalidad: subestima colas gruesas).

Signo de los autovectores: se fija para que la suma de cargas sea positiva
(el factor principal se lee como "mercado": choque negativo = caida).
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from app.valuation.risk_matrix import ANNUALIZATION_FACTOR

# Cuantiles normales estandar (z) para VaR parametrico.
_Z = {0.95: 1.6448536269514722, 0.99: 2.3263478740408408}


def _normal_es_factor(confidence: float) -> float:
    """ES normal por unidad de sigma: phi(z) / (1 - confianza).

    Media de la cola normal mas alla del VaR (perdida media cuando se
    supera el VaR), en multiplos de sigma. Siempre > z: el ES 99 es
    ~2,665 sigma frente a un VaR 99 de ~2,326 sigma.
    """
    z = _Z[confidence]
    phi = math.exp(-z * z / 2.0) / math.sqrt(2.0 * math.pi)
    return phi / (1.0 - confidence)
MAX_FACTORS = 5


def _validate(weights: np.ndarray, covariance: np.ndarray) -> None:
    if weights.ndim != 1 or covariance.ndim != 2:
        raise ValueError("weights debe ser 1-D y covariance 2-D")
    n = weights.shape[0]
    if n < 1 or covariance.shape != (n, n):
        raise ValueError("covariance debe ser N x N con N = len(weights)")
    if not (np.all(np.isfinite(weights)) and np.all(np.isfinite(covariance))):
        raise ValueError("weights/covariance con valores no finitos")


def factor_decomposition(
    weights: np.ndarray, covariance_annual: np.ndarray, tickers: list[str]
) -> dict[str, Any]:
    """Factores PCA, cuotas de varianza de la cartera y escenarios de estres.

    ``weights`` suma 1 sobre las posiciones incluidas y ``covariance_annual``
    es la covarianza anualizada de sus retornos diarios. Devuelve cifras sin
    redondear; el llamador redondea para la API.
    """
    _validate(weights, covariance_annual)
    if len(tickers) != weights.shape[0]:
        raise ValueError("tickers debe alinearse con weights")
    # Simetrizar: la covarianza estimada ya lo es salvo redondeo.
    cov = (covariance_annual + covariance_annual.T) / 2.0
    eigenvalues, eigenvectors = np.linalg.eigh(cov)
    order = np.argsort(eigenvalues)[::-1]
    eigenvalues = np.maximum(eigenvalues[order], 0.0)
    eigenvectors = eigenvectors[:, order]
    for column in range(eigenvectors.shape[1]):
        if eigenvectors[:, column].sum() < 0:
            eigenvectors[:, column] *= -1.0

    portfolio_variance = float(weights @ cov @ weights)
    portfolio_vol = math.sqrt(portfolio_variance) if portfolio_variance > 0 else 0.0
    total_variance = float(eigenvalues.sum())

    factors: list[dict[str, Any]] = []
    factor_variance_shares: list[float] = []
    for index in range(min(MAX_FACTORS, len(tickers))):
        loading = eigenvectors[:, index]
        exposure = float(weights @ (math.sqrt(eigenvalues[index]) * loading))
        share = (exposure * exposure / portfolio_variance) if portfolio_variance > 0 else 0.0
        factor_variance_shares.append(share)
        factors.append(
            {
                "factor": index + 1,
                "variance_share_universe": (
                    float(eigenvalues[index] / total_variance) if total_variance > 0 else 0.0
                ),
                "portfolio_variance_share": share,
                "portfolio_exposure": exposure,
                "loadings": {
                    ticker: float(loading[i]) for i, ticker in enumerate(tickers)
                },
            }
        )
    # Cuotas de TODOS los factores para las apuestas efectivas (no solo top-5).
    all_shares = []
    if portfolio_variance > 0:
        exposures = (eigenvectors.T @ weights) * np.sqrt(eigenvalues)
        all_shares = [float(e * e / portfolio_variance) for e in exposures]
    effective_bets = (
        1.0 / sum(share * share for share in all_shares) if all_shares else None
    )

    vols = np.sqrt(np.maximum(np.diagonal(cov), 0.0))
    weighted_vol = float(weights @ vols)
    diversification_ratio = (
        weighted_vol / portfolio_vol if portfolio_vol > 0 else None
    )

    scenarios = _stress_scenarios(weights, cov, vols, eigenvectors, eigenvalues, tickers)
    var = _parametric_var(weights, cov, portfolio_vol, tickers)
    return {
        "method": "pca_on_shrunk_covariance_annualized",
        "portfolio_vol_annualized": portfolio_vol,
        "effective_bets": effective_bets,
        "diversification_ratio": diversification_ratio,
        "factors": factors,
        "stress_scenarios": scenarios,
        "parametric_var": var,
        "assumptions": [
            "Factores = componentes principales de la covarianza encogida; no son factores economicos nombrados (mercado/tamano/valor).",
            "Escenarios deterministas declarados, sin probabilidad asignada.",
            "VaR/ES parametricos normales: subestiman colas gruesas; contrastar con el VaR/ES historico de Inteligencia.",
        ],
    }


def _stress_scenarios(
    weights: np.ndarray,
    cov: np.ndarray,
    vols: np.ndarray,
    eigenvectors: np.ndarray,
    eigenvalues: np.ndarray,
    tickers: list[str],
) -> list[dict[str, Any]]:
    portfolio_vol = math.sqrt(max(float(weights @ cov @ weights), 0.0))
    scenarios: list[dict[str, Any]] = []

    def add(code: str, label: str, position_returns: np.ndarray) -> None:
        scenarios.append(
            {
                "code": code,
                "label": label,
                "portfolio_return": float(weights @ position_returns),
                "position_returns": {
                    ticker: float(position_returns[i])
                    for i, ticker in enumerate(tickers)
                },
            }
        )

    if len(tickers) >= 1 and eigenvalues[0] > 0:
        factor_returns = math.sqrt(float(eigenvalues[0])) * eigenvectors[:, 0]
        add("factor1_minus_1sigma", "Factor principal -1 sigma (anual)", -factor_returns)
        add("factor1_minus_2sigma", "Factor principal -2 sigma (anual)", -2.0 * factor_returns)
    # Correlaciones a 1: la volatilidad pasa a la media ponderada de vols;
    # el impacto a -1 sigma de ese mundo sin diversificacion.
    if portfolio_vol > 0:
        corr1_vol = float(weights @ vols)
        add(
            "correlation_to_1_minus_1sigma",
            "Correlaciones a 1 y choque -1 sigma (anual)",
            -vols.copy(),
        )
        scenarios[-1]["vol_annualized_scenario"] = corr1_vol
        scenarios[-1]["vol_multiplier_vs_current"] = corr1_vol / portfolio_vol
        # Choque -1 sigma con la vol multiplicada: cada posicion cae en
        # proporcion a su beta frente a la cartera, (Sigma w)_i / sigma_p,
        # no todas lo mismo. Antes una posicion defensiva (o una cobertura
        # con beta negativa) caia igual que la mas volatil en el desglose
        # por posicion, aunque el impacto de cartera si cuadraba.
        betas = (cov @ weights) / portfolio_vol
        for multiplier in (1.5, 2.0):
            add(
                f"vol_x{format(multiplier, 'g').replace('.', '_')}_minus_1sigma",
                f"Volatilidad x{multiplier:g} y choque -1 sigma (anual)",
                -multiplier * betas,
            )
            scenarios[-1]["vol_annualized_scenario"] = multiplier * portfolio_vol
    for drop in (0.10, 0.20):
        add(
            f"uniform_minus_{int(drop * 100)}pct",
            f"Caida uniforme del {int(drop * 100)} % de las posiciones incluidas",
            -drop * np.ones_like(weights),
        )
    return scenarios


def _parametric_var(
    weights: np.ndarray, cov: np.ndarray, portfolio_vol_annual: float, tickers: list[str]
) -> dict[str, Any]:
    daily_vol = portfolio_vol_annual / math.sqrt(ANNUALIZATION_FACTOR)
    out: dict[str, Any] = {
        "method": "parametric_normal_zero_mean",
        "horizons": {},
        "component_share_1d_99": {},
    }
    for label, sessions in (("1d", 1), ("1m", 21)):
        horizon_vol = daily_vol * math.sqrt(sessions)
        horizon: dict[str, float] = {}
        for confidence in (0.95, 0.99):
            horizon[f"var_{int(confidence * 100)}"] = _Z[confidence] * horizon_vol
            horizon[f"es_{int(confidence * 100)}"] = (
                _normal_es_factor(confidence) * horizon_vol
            )
        out["horizons"][label] = horizon
    variance = float(weights @ cov @ weights)
    if variance > 0:
        shares = weights * (cov @ weights) / variance
        out["component_share_1d_99"] = {
            ticker: float(shares[i]) for i, ticker in enumerate(tickers)
        }
    return out
