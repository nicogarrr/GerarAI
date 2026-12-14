"""P9: Monte Carlo patrimonial, optimizador fiscal y anomalia de alertas."""
from decimal import Decimal

import pytest

from app.services.alert_anomaly import daily_changes_pct, score_move
from app.services.tax_harvest_optimizer import optimize_harvest
from app.services.wealth_montecarlo import wealth_montecarlo


def test_montecarlo_deterministic_and_ordered_percentiles():
    a = wealth_montecarlo(monthly=500, years=20, paths=1000)
    b = wealth_montecarlo(monthly=500, years=20, paths=1000)
    assert a == b
    p = a["terminal_today_money"]
    assert p["p10"] < p["p50"] < p["p90"]
    assert a["contributed"] == pytest.approx(500 * 12 * 20)
    # Mediana real por encima de lo aportado con mu 5 % e inflacion 2 %.
    assert p["p50"] > a["contributed"]


def test_montecarlo_zero_vol_matches_deterministic_growth():
    out = wealth_montecarlo(monthly=100, years=10, mu=0.05, sigma=0.0,
                            inflation=0.0, paths=200)
    p = out["terminal_nominal"]
    assert p["p10"] == pytest.approx(p["p90"], rel=1e-9)
    # FV anualidad mensual al 5 % efectivo
    r = 1.05 ** (1 / 12) - 1
    expected = 100 * (((1 + r) ** 120 - 1) / r)
    assert p["p50"] == pytest.approx(expected, rel=0.01)


def test_montecarlo_goal_probability_and_required_monthly():
    out = wealth_montecarlo(monthly=500, years=20, goal=200_000, paths=1000)
    assert 0.0 < out["goal_probability"] < 1.0
    assert out["expected_shortfall_today_money"] > 0
    required = out["required_monthly_for_goal_p50"]
    assert required is not None and required > 0
    check = wealth_montecarlo(monthly=required, years=20, goal=200_000, paths=1000)
    assert check["terminal_today_money"]["p50"] == pytest.approx(200_000, rel=0.02)


def test_montecarlo_rejects_bad_inputs():
    with pytest.raises(ValueError):
        wealth_montecarlo(monthly=-1, years=10)
    with pytest.raises(ValueError):
        wealth_montecarlo(monthly=100, years=10, goal=0)
    with pytest.raises(ValueError):
        wealth_montecarlo(monthly=100, years=10, paths=10)


def test_optimizer_covers_without_overharvesting():
    candidates = [
        {"ticker": "A", "computable_loss_eur": 8000},
        {"ticker": "B", "computable_loss_eur": 5000},
        {"ticker": "C", "computable_loss_eur": 3000},
    ]
    out = optimize_harvest(candidates, Decimal("10000"))
    assert [s["ticker"] for s in out["selected"]] == ["A", "B"]
    assert out["excess_carryforward_eur"] == pytest.approx(3000)
    assert out["uncovered_gains_eur"] == 0
    assert [n["ticker"] for n in out["not_needed_this_year"]] == ["C"]


def test_optimizer_prioritizes_expiring_and_declares_uncovered():
    candidates = [
        {"ticker": "NUEVA", "computable_loss_eur": 9000, "expires_year": 2030},
        {"ticker": "CADUCA", "computable_loss_eur": 4000, "expires_year": 2026},
    ]
    out = optimize_harvest(candidates, Decimal("20000"),
                           expiring_carryforward_eur=Decimal("1500"))
    assert out["selected"][0]["ticker"] == "CADUCA"
    assert out["uncovered_gains_eur"] == pytest.approx(7000)
    assert out["expiring_warning"]


def test_optimizer_without_compensable_gains_does_not_guess():
    out = optimize_harvest([{"ticker": "A", "computable_loss_eur": 100}], None)
    assert out["available"] is False


def test_anomaly_severity_and_min_history():
    history = [0.5, -0.4, 0.3, -0.2, 0.1] * 10
    normal = score_move(0.4, history)
    assert normal["severity"] == "normal"
    extreme = score_move(-8.0, history)
    assert extreme["severity"] == "extremo"
    assert extreme["percentile_abs"] == pytest.approx(100.0)
    short = score_move(-8.0, history[:10])
    assert short["available"] is False and short["severity"] is None


def test_daily_changes_pct():
    assert daily_changes_pct([100, 110, 99]) == pytest.approx([10.0, -10.0])
    assert daily_changes_pct([0, 10]) == []
