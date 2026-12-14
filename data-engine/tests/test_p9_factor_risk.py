"""P9: descomposicion factorial PCA, escenarios de estres y VaR parametrico."""
import math

import numpy as np
import pytest

from app.valuation.factor_risk import factor_decomposition


def _cov(vols, corr):
    vols = np.array(vols, dtype=float)
    return np.outer(vols, vols) * np.array(corr, dtype=float)


def test_factor_shares_sum_to_portfolio_variance():
    weights = np.array([0.5, 0.3, 0.2])
    cov = _cov([0.20, 0.30, 0.15], [[1, 0.6, 0.2], [0.6, 1, 0.3], [0.2, 0.3, 1]])
    out = factor_decomposition(weights, cov, ["A", "B", "C"])
    shares = [f["portfolio_variance_share"] for f in out["factors"]]
    assert sum(shares) == pytest.approx(1.0, abs=1e-9)
    assert out["portfolio_vol_annualized"] == pytest.approx(math.sqrt(weights @ cov @ weights))
    assert 1.0 <= out["effective_bets"] <= 3.0
    assert out["diversification_ratio"] > 1.0
    # Factor principal: cargas con suma positiva (se lee como mercado).
    assert sum(out["factors"][0]["loadings"].values()) > 0


def test_single_asset_is_one_effective_bet():
    out = factor_decomposition(np.array([1.0]), np.array([[0.04]]), ["A"])
    assert out["effective_bets"] == pytest.approx(1.0)
    assert out["factors"][0]["portfolio_variance_share"] == pytest.approx(1.0)
    assert out["diversification_ratio"] == pytest.approx(1.0)


def test_uncorrelated_equal_vol_spreads_bets():
    weights = np.array([0.5, 0.5])
    cov = _cov([0.2, 0.2], [[1, 0], [0, 1]])
    out = factor_decomposition(weights, cov, ["A", "B"])
    assert out["effective_bets"] == pytest.approx(2.0, abs=1e-9)


def test_stress_scenarios_are_coherent():
    weights = np.array([0.6, 0.4])
    cov = _cov([0.25, 0.20], [[1, 0.5], [0.5, 1]])
    out = factor_decomposition(weights, cov, ["A", "B"])
    by_code = {s["code"]: s for s in out["stress_scenarios"]}
    # -2 sigma = doble impacto que -1 sigma, posicion a posicion.
    for ticker in ("A", "B"):
        assert by_code["factor1_minus_2sigma"]["position_returns"][ticker] == pytest.approx(
            2 * by_code["factor1_minus_1sigma"]["position_returns"][ticker]
        )
    assert by_code["uniform_minus_20pct"]["portfolio_return"] == pytest.approx(-0.20)
    # Correlacion a 1: vol >= vol actual y retorno -1 sigma = -vol escenario.
    corr1 = by_code["correlation_to_1_minus_1sigma"]
    assert corr1["vol_multiplier_vs_current"] >= 1.0
    assert corr1["portfolio_return"] == pytest.approx(-corr1["vol_annualized_scenario"])
    assert by_code["vol_x2_minus_1sigma"]["portfolio_return"] == pytest.approx(
        -2 * out["portfolio_vol_annualized"]
    )


def test_parametric_var_scales_with_horizon_and_components_sum_one():
    weights = np.array([0.7, 0.3])
    cov = _cov([0.30, 0.10], [[1, 0.1], [0.1, 1]])
    out = factor_decomposition(weights, cov, ["A", "B"])
    var = out["parametric_var"]
    assert var["horizons"]["1m"]["var_99"] == pytest.approx(
        var["horizons"]["1d"]["var_99"] * math.sqrt(21)
    )
    assert var["horizons"]["1d"]["var_99"] > var["horizons"]["1d"]["var_95"] > 0
    assert sum(var["component_share_1d_99"].values()) == pytest.approx(1.0, abs=1e-9)


def test_invalid_inputs_raise():
    with pytest.raises(ValueError):
        factor_decomposition(np.array([0.5, 0.5]), np.eye(3), ["A", "B"])
    with pytest.raises(ValueError):
        factor_decomposition(np.array([1.0]), np.array([[float("nan")]]), ["A"])
    with pytest.raises(ValueError):
        factor_decomposition(np.array([1.0]), np.array([[0.04]]), ["A", "B"])
