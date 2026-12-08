"""Valorador Monte Carlo de opciones: contra Black-Scholes cerrado, sin red."""
from __future__ import annotations

import itertools
from math import exp, sqrt

import pytest

from app.services.options_education import Inputs, european_price
from app.services.options_mc import (
    MAX_PATHS,
    MAX_STEPS,
    MCResult,
    mc_asian,
    mc_barrier,
    mc_european,
)


def _x(kind="call", spot=100.0, strike=100.0, years=1.0, rate=0.03, q=0.01, vol=0.2):
    return Inputs(spot=spot, strike=strike, years=years, rate=rate,
                  dividend_yield=q, volatility=vol, kind=kind)


def test_european_matches_black_scholes_inside_ci_on_a_grid():
    for kind, k, vol, t in itertools.product(("call", "put"), (80, 100, 120), (0.15, 0.4), (0.25, 1.0)):
        x = _x(kind, strike=k, vol=vol, years=t)
        r = mc_european(x, paths=40_000, seed=7)
        assert abs(r.price - european_price(x)) <= 3 * r.std_error, (kind, k, vol, t)


def test_base_case_bs_inside_95_ci_and_ci_shape():
    x = _x()
    r = mc_european(x, paths=100_000, seed=11)
    assert isinstance(r, MCResult)
    assert r.ci_low < european_price(x) < r.ci_high
    assert r.ci_low == pytest.approx(r.price - 1.96 * r.std_error)
    assert r.ci_high == pytest.approx(r.price + 1.96 * r.std_error)
    assert r.paths == 100_000 and r.seed == 11


def test_error_shrinks_like_inverse_sqrt_n():
    x = _x()
    a = mc_european(x, paths=10_000, seed=3, antithetic=False).std_error
    b = mc_european(x, paths=160_000, seed=3, antithetic=False).std_error
    assert b == pytest.approx(a / 4, rel=0.15)


def test_antithetic_reduces_variance_and_is_reproducible():
    x = _x()
    plain = mc_european(x, paths=20_000, seed=5, antithetic=False)
    anti = mc_european(x, paths=20_000, seed=5, antithetic=True)
    assert anti.std_error < plain.std_error
    assert mc_european(x, paths=20_000, seed=5, antithetic=True) == anti
    assert mc_european(x, paths=20_000, seed=6, antithetic=True) != anti


def test_put_call_parity_within_error():
    c = _x("call")
    p = _x("put")
    rc = mc_european(c, paths=100_000, seed=9)
    rp = mc_european(p, paths=100_000, seed=9)
    forward = c.spot * exp(-c.dividend_yield * c.years) - c.strike * exp(-c.rate * c.years)
    assert abs((rc.price - rp.price) - forward) <= 3 * sqrt(rc.std_error**2 + rp.std_error**2)


def test_asian_call_cheaper_than_european_and_between_zero_and_it():
    x = _x(vol=0.3)
    a = mc_asian(x, steps=52, paths=60_000, seed=2)
    e = european_price(x)
    assert 0 < a.price < e - 3 * a.std_error


def test_asian_with_one_step_equals_european():
    x = _x()
    a = mc_asian(x, steps=1, paths=60_000, seed=4)
    assert abs(a.price - european_price(x)) <= 3 * a.std_error


@pytest.mark.parametrize("kind,btype,barrier", [
    ("call", "up", 130.0), ("put", "up", 130.0), ("call", "down", 80.0), ("put", "down", 80.0)])
def test_knock_in_plus_knock_out_equals_vanilla(kind, btype, barrier):
    x = _x(kind)
    out = mc_barrier(x, barrier=barrier, barrier_type=btype, knock="out", steps=50, paths=40_000, seed=8)
    inn = mc_barrier(x, barrier=barrier, barrier_type=btype, knock="in", steps=50, paths=40_000, seed=8)
    assert abs((out.price + inn.price) - european_price(x)) <= 4 * sqrt(out.std_error**2 + inn.std_error**2)


def test_barrier_in_plus_out_is_exact_on_same_paths():
    x = _x()
    kw = dict(barrier=120.0, barrier_type="up", steps=40, paths=30_000, seed=1)
    out = mc_barrier(x, knock="out", **kw)
    inn = mc_barrier(x, knock="in", **kw)
    van = mc_barrier(x, knock="out", **{**kw, "barrier": 1e9})
    assert out.price + inn.price == pytest.approx(van.price, abs=1e-9)


def test_barrier_far_away_out_is_vanilla_and_far_in_is_zero():
    x = _x()
    far = mc_barrier(x, barrier=1e6, barrier_type="up", knock="in", steps=20, paths=20_000, seed=1)
    assert far.price == 0.0 and far.std_error == 0.0
    near_out = mc_barrier(x, barrier=100.5, barrier_type="up", knock="out", steps=100, paths=20_000, seed=1)
    assert near_out.price < 0.5


def test_zero_vol_and_zero_time():
    x = _x(vol=0.0)
    r = mc_european(x, paths=1000, seed=1)
    assert r.price == pytest.approx(european_price(x)) and r.std_error == pytest.approx(0.0, abs=1e-12)
    t0 = mc_european(_x(years=0.0, strike=90.0), paths=1000, seed=1)
    assert t0.price == 10.0 and t0.std_error == 0.0


@pytest.mark.parametrize("call,exc", [
    (lambda: mc_european(_x(), paths=0), ValueError),
    (lambda: mc_european(_x(), paths=MAX_PATHS + 1), ValueError),
    (lambda: mc_european(_x(), paths=True), ValueError),
    (lambda: mc_european(_x(), paths=1000.5), ValueError),
    (lambda: mc_european(_x(), paths=1000, seed=-1), ValueError),
    (lambda: mc_asian(_x(), steps=0), ValueError),
    (lambda: mc_asian(_x(), steps=MAX_STEPS + 1), ValueError),
    (lambda: mc_asian(_x(), steps=MAX_STEPS, paths=MAX_PATHS), ValueError),
    (lambda: mc_barrier(_x(), barrier=90.0, barrier_type="up", knock="out"), ValueError),
    (lambda: mc_barrier(_x(), barrier=110.0, barrier_type="down", knock="out"), ValueError),
    (lambda: mc_barrier(_x(), barrier=-1.0, barrier_type="up", knock="out"), ValueError),
    (lambda: mc_barrier(_x(), barrier=float("nan"), barrier_type="up", knock="out"), ValueError),
    (lambda: mc_barrier(_x(), barrier=120.0, barrier_type="side", knock="out"), ValueError),
    (lambda: mc_barrier(_x(), barrier=120.0, barrier_type="up", knock="maybe"), ValueError),
])
def test_input_validation(call, exc):
    with pytest.raises(exc):
        call()


@pytest.mark.parametrize("antithetic", [True, False])
def test_reported_std_error_is_calibrated(antithetic):
    import numpy as np
    x = _x()
    runs = [mc_european(x, paths=2_000, seed=s, antithetic=antithetic) for s in range(60)]
    spread = float(np.std([r.price for r in runs], ddof=1))
    mean_se = float(np.mean([r.std_error for r in runs]))
    assert mean_se == pytest.approx(spread, rel=0.25)


@pytest.mark.parametrize("kind,btype,barrier", [
    ("call", "up", 130.0), ("call", "down", 90.0), ("put", "up", 110.0), ("put", "down", 70.0)])
def test_knock_out_is_positive_and_below_vanilla(kind, btype, barrier):
    x = _x(kind)
    out = mc_barrier(x, barrier=barrier, barrier_type=btype, knock="out", steps=50, paths=40_000, seed=3)
    assert 0 < out.price < european_price(x) - 3 * out.std_error


def test_down_barrier_is_not_treated_as_up():
    x = _x("call")
    deep = mc_barrier(x, barrier=50.0, barrier_type="down", knock="out", steps=50, paths=40_000, seed=3)
    assert abs(deep.price - european_price(x)) < 0.2


def test_literal_limits_and_antithetic_parity_rule():
    assert (MAX_PATHS, MAX_STEPS) == (200_000, 366)
    with pytest.raises(ValueError):
        mc_european(_x(), paths=200_002, antithetic=False)
    with pytest.raises(ValueError):
        mc_asian(_x(), steps=367, paths=2)
    with pytest.raises(ValueError):
        mc_european(_x(), paths=1001)
    with pytest.raises(ValueError):
        mc_european(_x(), paths=1000.0, antithetic=False)


# --- Valores exactos con caminos inyectados (independientes del generador aleatorio) ---
import statistics  # noqa: E402

import numpy as np  # noqa: E402

import app.services.options_mc as mod  # noqa: E402

_PATHS = np.array([
    [105.0, 115.0, 120.0],  # toca 120 exacto, payoff 20
    [105.0, 110.0, 112.0],  # nunca toca, payoff 12
    [95.0, 101.0, 130.0],   # supera 120, payoff 30
    [99.0, 98.0, 96.0],     # payoff 0
])


@pytest.fixture
def fake_paths(monkeypatch):
    calls = []

    def fake(x, steps, paths, seed, antithetic):
        calls.append((steps, paths, seed, antithetic))
        assert paths == _PATHS.shape[0]
        return _PATHS[:, -steps:] if steps == 1 else _PATHS

    monkeypatch.setattr(mod, "_simulate", fake)
    return calls


def _flat(rate=0.0):
    return _x(rate=rate, q=0.0, years=1.0)


def test_european_uses_one_step_exact_value_and_ddof1(fake_paths):
    r = mc_european(_flat(0.05), paths=4, seed=1, antithetic=False)
    pay = [20.0, 12.0, 30.0, 0.0]
    disc = exp(-0.05)
    assert fake_paths == [(1, 4, 1, False)]
    assert r.price == pytest.approx(disc * statistics.mean(pay), abs=1e-12)
    assert r.std_error == pytest.approx(disc * statistics.stdev(pay) / 2, abs=1e-12)
    assert (r.ci_low, r.ci_high) == pytest.approx(
        (r.price - 1.96 * r.std_error, r.price + 1.96 * r.std_error))


def test_antithetic_pairs_are_rows_i_and_i_plus_half(fake_paths):
    r = mc_european(_flat(), paths=4, seed=1, antithetic=True)
    units = [(20.0 + 30.0) / 2, (12.0 + 0.0) / 2]
    assert r.price == pytest.approx(statistics.mean(units))
    assert r.std_error == pytest.approx(statistics.stdev(units) / sqrt(2))


def test_asian_exact_value(fake_paths):
    r = mc_asian(_flat(), steps=3, paths=4, seed=1, antithetic=False)
    pay = [max(float(np.mean(row)) - 100.0, 0.0) for row in _PATHS]
    assert r.price == pytest.approx(statistics.mean(pay), abs=1e-12)
    assert r.std_error == pytest.approx(statistics.stdev(pay) / 2, abs=1e-12)


def test_barrier_touch_exactly_counts_as_hit_and_in_plus_out_is_vanilla(fake_paths):
    kw = dict(barrier=120, barrier_type="up", steps=3, paths=4, seed=1, antithetic=False)
    out = mc_barrier(_flat(), knock="out", **kw)
    inn = mc_barrier(_flat(), knock="in", **kw)
    assert out.price == pytest.approx(3.0) and out.std_error == pytest.approx(3.0)
    assert inn.price == pytest.approx(12.5) and inn.std_error == pytest.approx(7.5)
    assert out.price + inn.price == pytest.approx(15.5)


def test_down_barrier_touch_exact(fake_paths):
    # Barrera 95 abajo: la fila 2 la toca en 95 exacto (y paga 30 de call): queda fuera.
    out = mc_barrier(_flat(), barrier=95, barrier_type="down", knock="out", steps=3,
                     paths=4, seed=1, antithetic=False)
    assert out.price == pytest.approx(statistics.mean([20.0, 12.0, 0.0, 0.0]))
    # Barrera 96 abajo, put knock-in: filas 2 (95) y 3 (96 exacto, paga 4).
    inn = mc_barrier(_x("put", strike=100.0, rate=0.0, q=0.0), barrier=96, barrier_type="down",
                     knock="in", steps=3, paths=4, seed=1, antithetic=False)
    assert inn.price == pytest.approx(statistics.mean([0.0, 0.0, 0.0, 4.0]))


@pytest.mark.parametrize("btype", ["up", "down"])
def test_barrier_equal_to_spot_is_rejected(btype):
    for knock in ("in", "out"):
        with pytest.raises(ValueError):
            mc_barrier(_x(), barrier=100.0, barrier_type=btype, knock=knock)


@pytest.mark.parametrize("paths,antithetic,ok", [
    (1, False, False), (2, False, True), (2, True, False), (3, True, False),
    (4, True, True), (4, False, True)])
def test_minimum_paths_so_that_std_error_exists(paths, antithetic, ok):
    if ok:
        r = mc_european(_x(), paths=paths, seed=1, antithetic=antithetic)
        assert r.std_error > 0 and r.ci_low < r.ci_high
    else:
        with pytest.raises(ValueError):
            mc_european(_x(), paths=paths, seed=1, antithetic=antithetic)


def test_notice_travels_with_the_result():
    e = mc_european(_x(), paths=1000, seed=1)
    a = mc_asian(_x(), steps=4, paths=1000, seed=1)
    b = mc_barrier(_x(), barrier=120, barrier_type="up", knock="out", steps=4, paths=1000, seed=1)
    for r in (e, a, b):
        assert "educativo" in r.notice.lower() and "no precio de mercado" in r.notice.lower()
    assert "discreta" not in e.notice.lower() and "discreta" not in a.notice.lower()
    assert "promedio aritmetico discreto" in a.notice.lower() and "promedio" not in e.notice.lower()
    assert "discreta" in b.notice.lower()


def test_strict_integers_and_seed_bounds():
    for bad in (True, False, 10.0, "10", None):
        with pytest.raises(ValueError):
            mc_asian(_x(), steps=bad, paths=1000)
    with pytest.raises(ValueError):
        mc_asian(_x(), steps=4, paths=True)
    with pytest.raises(ValueError):
        mc_european(_x(), paths=1000, seed=True)
    with pytest.raises(ValueError):
        mc_european(_x(), paths=1000, seed=2**32)
    assert mc_european(_x(), paths=1000, seed=2**32 - 1).seed == 2**32 - 1
    for bad in (True, "120", None):
        for btype in ("up", "down"):
            with pytest.raises(ValueError):
                mc_barrier(_x(), barrier=bad, barrier_type=btype, knock="out")
    assert mc_barrier(_x(), barrier=120, barrier_type="up", knock="out", steps=4, paths=1000)


def test_pinned_value_for_fixed_seed():
    # Fija el flujo del generador (PCG64, numpy 2.x): si cambia, se revisa a conciencia.
    r = mc_european(_x(), paths=20_000, seed=12345)
    assert r.price == pytest.approx(PINNED_PRICE, rel=1e-9)
    assert r.std_error == pytest.approx(PINNED_SE, rel=1e-9)


PINNED_PRICE = 8.828779805021927
PINNED_SE = 0.0748564934840416
