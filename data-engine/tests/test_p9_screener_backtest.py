"""P9: scoring transversal robusto y validacion con embargo/estabilidad."""
import pytest

from app.services.cross_sectional_scoring import (
    composite_scores,
    directional_percentile,
    percentile_rank,
    robust_z,
)
from app.services.strategy_lab_validation import (
    oos_stability,
    walk_forward,
    walk_forward_windows,
)


def test_percentile_needs_min_sample():
    assert percentile_rank(3, [1, 2, 3]) is None
    assert percentile_rank(3, [1, 2, 3, 4, 5]) == pytest.approx(50.0)
    assert percentile_rank(5, [1, 2, 3, 4, 5]) == pytest.approx(90.0)


def test_directional_percentile_inverts_for_lower_better():
    universe = [1, 2, 3, 4, 5]
    assert directional_percentile(1, universe, "lower") == pytest.approx(90.0)
    assert directional_percentile(1, universe, "higher") == pytest.approx(10.0)
    assert directional_percentile(None, universe, "higher") is None
    assert directional_percentile(1, universe, "sideways") is None


def test_robust_z_winsorizes_and_handles_zero_mad():
    universe = [1, 2, 3, 4, 5, 6, 7]
    assert robust_z(4, universe) == pytest.approx(0.0)
    assert robust_z(1000, universe) == pytest.approx(3.0)
    assert robust_z(1, [1, 1, 1, 1, 1, 2]) is None


def test_composite_never_imputes_and_declares_coverage():
    rows = [
        {"roe": 0.30, "debt": 0.5},
        {"roe": 0.10, "debt": 2.0},
        {"roe": 0.20, "debt": None},
        {"roe": 0.05, "debt": 3.0},
        {"roe": 0.25, "debt": 1.0},
        {"roe": None, "debt": None},
    ]
    out = composite_scores(rows, {"roe": "higher", "debt": "lower"})
    assert out[0]["score"] > out[1]["score"]
    assert out[2]["coverage"] == pytest.approx(0.5)
    assert out[2]["score"] is not None
    assert out[5]["score"] is None and out[5]["coverage"] == 0.0


def test_embargo_purges_between_train_and_test():
    windows = walk_forward_windows(100, train=40, test=20, embargo=5)
    assert windows[0] == (0, 40, 45, 65)
    assert windows[1] == (25, 65, 70, 90)
    # embargo=0 reproduce el historico
    assert walk_forward_windows(60, train=40, test=20) == [(0, 40, 40, 60)]
    with pytest.raises(ValueError):
        walk_forward_windows(60, train=40, test=20, embargo=-1)


def test_walk_forward_with_embargo_declares_it():
    data = [0.001 if i % 2 else -0.0005 for i in range(300)]
    out = walk_forward([{"k": 1}], lambda p, lo, hi: data[lo:hi], 300,
                       train=100, test=50, embargo=5)
    assert out["embargo"] == 5
    assert any("Embargo de 5" in aviso for aviso in out["avisos"])
    assert out["ventanas"][0]["test"] == [105, 155]
    assert "estabilidad_oos" in out


def test_oos_stability_segments_and_insufficient():
    good = [0.002, -0.001] * 100
    out = oos_stability(good, segments=4)
    assert len(out["segmentos"]) == 4
    assert out["fraccion_positiva"] == pytest.approx(1.0)
    short = oos_stability([0.01] * 10)
    assert short["peor_sharpe"] is None and short["motivo"]
