"""Volatilidad/Sharpe cifra a cifra: inteligencia = tearsheet.

La misma serie de retornos diarios daba dos volatilidades y dos Sharpe:
inteligencia de cartera usaba ``pstdev`` (ddof=0) y el tearsheet
``np.std(ddof=1)``. Con [2 %, 0 %]: 15,87 %/15,87 frente a
22,45 %/11,22; con 8 retornos: 16,37 %/5,96 frente a 17,50 %/5,58
(factor sqrt(n/(n-1))). La definición canónica vive en
``portfolio_performance`` (muestral, como quantstats/pandas) y ambas
superficies la consumen; el error de seguimiento también.
"""

import math
import statistics

import pytest

from app.services.portfolio_performance import annualized_volatility, sharpe_ratio
from app.services.tearsheet_service import compute_metrics

SERIES = [
    [0.02, 0.0],
    [0.01, -0.005, 0.02, -0.015, 0.008, 0.003, -0.002, 0.012],
    [-0.03, -0.01, 0.005, -0.02],
    [0.001, -0.002] * 126,
]


@pytest.mark.parametrize("returns", SERIES)
def test_volatilidad_es_la_muestral_del_tearsheet(returns):
    expected = statistics.stdev(returns) * math.sqrt(252)
    assert annualized_volatility(returns) == pytest.approx(expected, rel=1e-12)
    # Nunca la poblacional que pintaba inteligencia.
    population = statistics.pstdev(returns) * math.sqrt(252)
    assert annualized_volatility(returns) != pytest.approx(population, rel=1e-9)


@pytest.mark.parametrize("returns", SERIES)
def test_sharpe_inteligencia_y_tearsheet_misma_cifra(returns):
    tearsheet = compute_metrics(returns, periods=252, risk_free=0.0)
    assert sharpe_ratio(returns) == pytest.approx(tearsheet["sharpe"], rel=1e-12)
    # El Sharpe que sale de la volatilidad canónica es el mismo número:
    # media anualizada / volatilidad anualizada.
    from_volatility = (
        statistics.fmean(returns) * 252 / annualized_volatility(returns)
    )
    assert sharpe_ratio(returns) == pytest.approx(from_volatility, rel=1e-12)


def test_cifras_antes_y_despues_caso_extremo_n2():
    returns = [0.02, 0.0]
    assert annualized_volatility(returns) == pytest.approx(0.224499, abs=1e-6)
    assert sharpe_ratio(returns) == pytest.approx(11.2250, abs=1e-4)


def test_sharpe_con_tipo_sin_riesgo_cuadra_con_tearsheet():
    returns = SERIES[1]
    tearsheet = compute_metrics(returns, periods=252, risk_free=0.0001)
    assert sharpe_ratio(returns, risk_free=0.0001) == pytest.approx(
        tearsheet["sharpe"], rel=1e-12
    )


def test_sin_dato_no_hay_cifra():
    for returns in ([], [0.01], [0.01, float("nan")], [0.01, float("inf")]):
        assert annualized_volatility(returns) is None
        assert sharpe_ratio(returns) is None
    # Serie plana: volatilidad 0 real, Sharpe no definido (no infinito).
    assert annualized_volatility([0.001, 0.001, 0.001]) == 0.0
    assert sharpe_ratio([0.001, 0.001, 0.001]) is None
    assert compute_metrics([0.001, 0.001, 0.001])["sharpe"] is None
