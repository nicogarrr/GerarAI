"""Backtest PIT del screener: sin lookahead, con costes y benchmark.

La propiedad central que se prueba: una cifra publicada DESPUÉS de la
decisión no puede cambiar la selección de esa decisión, aunque sea la
que haría ganar a la estrategia. Si eso se rompe, el backtest miente.
"""

from datetime import date, timedelta

import pytest

from app.services.screener_backtest import Criterion, Observation, run_screener_backtest

START = date(2020, 1, 1)
DAYS = [START + timedelta(days=i) for i in range(365 * 3) if (START + timedelta(days=i)).weekday() < 5]


def _prices(growth: dict[str, float]) -> dict[str, list[tuple[date, float]]]:
    return {
        ticker: [(day, 100.0 * (1 + rate) ** i) for i, day in enumerate(DAYS)]
        for ticker, rate in growth.items()
    }


def _bench(rate: float = 0.0002) -> list[tuple[date, float]]:
    return [(day, 100.0 * (1 + rate) ** i) for i, day in enumerate(DAYS)]


def _obs(ticker: str, value: float, known: date) -> Observation:
    return Observation(ticker=ticker, metric="roic", value=value, known_at=known)


def _run(observations, prices=None, **kwargs):
    params = {
        "criteria": [Criterion("roic", ">=", 0.10)],
        "ranking_metric": "roic",
        "top_n": 1,
        "rebalance": "quarterly",
        "observations": observations,
        "prices": prices or _prices({"AAA": 0.001, "BBB": 0.0001}),
        "benchmark": _bench(),
    }
    params.update(kwargs)
    return run_screener_backtest(**params)


def test_future_filing_cannot_change_past_selection():
    # BBB parece mejor, pero su cifra se publica en 2022: en 2020-2021 la
    # selección PIT solo puede ser AAA. Un motor con lookahead elegiría BBB.
    yearly_aaa = [_obs("AAA", 0.20, date(year, 3, 1)) for year in (2019, 2020, 2021, 2022)]
    out = _run([*yearly_aaa, _obs("BBB", 0.90, date(2022, 6, 1))])
    assert out["estado"] == "ok"
    early = [r for r in out["rebalanceos"] if r["decision"] < "2022-06-01"]
    assert early and all(
        [s["ticker"] for s in r["seleccionadas"]] == ["AAA"] for r in early
    )
    for row in out["rebalanceos"]:
        if row["max_conocido_desde"]:
            assert row["max_conocido_desde"] <= row["decision"]


def test_execution_is_next_session_after_decision():
    out = _run([_obs("AAA", 0.20, date(2019, 6, 1))])
    for row in out["rebalanceos"]:
        assert row["ejecucion"] > row["decision"]


def test_costs_drag_net_below_gross_and_are_declared():
    out = _run(
        [_obs("AAA", 0.20, date(2019, 6, 1)), _obs("BBB", 0.30, date(2019, 6, 1))],
        commission_bps=50,
        slippage_bps=50,
    )
    assert out["neto"]["valor_final"] < out["bruto"]["valor_final"]
    assert out["costes_totales"] > 0
    assert out["supuestos"]["coste_por_lado_bps"] == 100
    assert out["rotacion_anual"] is not None


def test_benchmark_compared_from_same_start():
    out = _run([_obs("AAA", 0.20, date(2019, 6, 1))])
    assert out["benchmark"] is not None
    assert out["exceso_cagr"] == pytest.approx(
        out["neto"]["cagr"] - out["benchmark"]["cagr"]
    )
    assert out["periodos_comparados"] >= 1
    assert out["curva"][0]["benchmark"] is not None


def test_missing_and_stale_data_exclude_never_impute():
    # AAA sin dato publicado a tiempo; BBB con dato caduco (>550 días).
    out = _run([_obs("AAA", 0.50, date(2023, 1, 1)), _obs("BBB", 0.50, date(2018, 1, 1))])
    assert out["estado"] == "insuficiente"
    assert out["neto"] is None and out["motivo"]
    excluded = out["rebalanceos"][0]["excluidas"]
    assert excluded["sin_dato"] + excluded["caduco"] == 2


def test_warnings_declare_survivorship_and_restatement():
    out = _run([_obs("AAA", 0.20, date(2019, 6, 1))])
    text = " ".join(out["avisos"]).lower()
    assert "supervivencia" in text and "reexpres" in text


def test_invalid_inputs_raise():
    with pytest.raises(ValueError):
        _run([_obs("AAA", 0.2, date(2019, 1, 1))], top_n=0)
    with pytest.raises(ValueError):
        run_screener_backtest(
            criteria=[Criterion("roic", "~", 0.1)],
            ranking_metric="roic",
            observations=[],
            prices={},
            benchmark=_bench(),
        )


def test_flat_prices_count_entry_cost_against_starting_capital():
    result = _run(
        [_obs("AAA", 0.20, date(year, 1, 1)) for year in (2019, 2020, 2021, 2022)],
        prices=_prices({"AAA": 0.0}),
        benchmark=_bench(0.0),
        commission_bps=100,
        slippage_bps=0,
    )
    assert result["estado"] == "ok"
    assert result["neto"]["valor_final"] == pytest.approx(99)
    for metrics in (result["neto"], result["benchmark"]):
        assert metrics["retorno_total"] == pytest.approx(-0.01)
        assert metrics["max_drawdown"] == pytest.approx(-0.01)
        assert metrics["cagr"] < 0
    assert result["bruto"]["retorno_total"] == pytest.approx(0)
    assert result["exceso_cagr"] == pytest.approx(0)
    assert len({point["fecha"] for point in result["curva"]}) == len(result["curva"])
    assert result["curva"][0]["neto"] == pytest.approx(99)
    assert result["costes_totales"] == pytest.approx(1)


def test_flat_prices_without_fees_still_return_zero():
    result = _run(
        [_obs("AAA", 0.20, date(year, 1, 1)) for year in (2019, 2020, 2021, 2022)],
        prices=_prices({"AAA": 0.0}),
        benchmark=_bench(0.0),
        commission_bps=0,
        slippage_bps=0,
    )
    for metrics in (result["neto"], result["bruto"], result["benchmark"]):
        assert metrics["retorno_total"] == pytest.approx(0)
        assert metrics["cagr"] == pytest.approx(0)
        assert metrics["max_drawdown"] == pytest.approx(0)
