"""Huecos comparables 4 (TWRR/MWRR), 5 (validación factor) y 7 (asignador DCA)."""

from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.services.factor_validation import validate_factor
from app.services.portfolio_performance import performance_from_segment, xirr
from app.services.rebalance_allocator import allocate_contribution_to_targets


def _snap(day, nav, flow=0, currency="EUR", meta=None):
    return SimpleNamespace(
        snapshot_date=day,
        total_value_base=Decimal(str(nav)),
        net_external_flow_base=Decimal(str(flow)),
        base_currency=currency,
        metadata_=meta or {},
    )


# --- 4: TWRR + MWRR/XIRR + timing -------------------------------------------


def test_xirr_known_rate():
    flows = [(date(2025, 1, 1), -1000.0), (date(2026, 1, 1), 1100.0)]
    assert xirr(flows) == pytest.approx(0.10, abs=0.002)
    assert xirr([(date(2025, 1, 1), -1000.0)]) is None
    assert xirr([(date(2025, 1, 1), 100.0), (date(2026, 1, 1), 100.0)]) is None


def test_performance_timing_positive_when_contribution_before_gain():
    base = date(2025, 1, 1)
    # NAV 1000 -> aporta 1000 a mitad de año -> termina 2600.
    # daily_return del tramo: 0 % y +30 % sobre 2000 (2600-0)/2000-1.
    segment = [
        _snap(base, 1000),
        _snap(base + timedelta(days=182), 2000, flow=1000),
        _snap(base + timedelta(days=365), 2600),
    ]
    result = performance_from_segment(segment, [0.0, 0.30])
    assert result["status"] == "ok"
    assert result["twrr_cumulative"] == pytest.approx(0.30)
    assert result["twrr_annualized"] == pytest.approx(0.30, abs=0.01)
    # XIRR: -1000, -1000 a mitad, +2600 => por encima del 30 % (timing +).
    assert result["mwrr_xirr"] > result["twrr_annualized"]
    assert result["timing_effect"] == pytest.approx(
        result["mwrr_xirr"] - result["twrr_annualized"]
    )
    assert result["net_external_flow_base"] == 1000.0


def test_performance_short_stretch_not_annualized():
    base = date(2026, 1, 1)
    segment = [_snap(base, 1000), _snap(base + timedelta(days=10), 1100)]
    result = performance_from_segment(segment, [0.10])
    assert result["twrr_cumulative"] == pytest.approx(0.10)
    assert result["twrr_annualized"] is None
    assert result["mwrr_xirr"] is None
    assert result["reason"] == "tramo_corto_sin_anualizar"


def test_performance_ambiguous_flows_block_mwrr_not_twrr():
    base = date(2025, 1, 1)
    segment = [
        _snap(base, 1000),
        _snap(base + timedelta(days=365), 1200, meta={"ambiguous_external_flows": [1]}),
    ]
    result = performance_from_segment(segment, [0.20])
    assert result["twrr_cumulative"] == pytest.approx(0.20)
    assert result["mwrr_xirr"] is None
    assert result["reason"] == "flujos_ambiguos"


def test_performance_without_base_snapshot():
    base = date(2025, 1, 1)
    segment = [_snap(base, 1100), _snap(base + timedelta(days=365), 1320)]
    result = performance_from_segment(segment, [0.10, 0.20])
    assert result["twrr_cumulative"] == pytest.approx(0.32)
    assert result["mwrr_xirr"] is None
    assert result["reason"] == "sin_foto_base"


# --- 5: validación pro_score IC/RankIC/cuantiles/decaimiento -----------------


def _panel(n_dates=4, n_names=20, decay=False):
    obs = []
    for d in range(n_dates):
        signal = date(2025, 1, 1) + timedelta(days=30 * d)
        for i in range(n_names):
            score = float(i)
            ret21 = i * 0.001  # score alto -> retorno alto: IC ~ 1
            ret126 = 0.0 if decay else i * 0.002
            obs.append(
                {
                    "signal_date": signal.isoformat(),
                    "entry_date": (signal + timedelta(days=1)).isoformat(),
                    "ticker": f"T{i}",
                    "score": score,
                    "entry_price": 100.0,
                    "exit_prices": {"21": 100.0 * (1 + ret21), "126": 100.0 * (1 + ret126)},
                }
            )
    return obs


def test_factor_validation_ic_quantiles_and_decay():
    result = validate_factor(_panel(decay=True), quantiles=5, min_names=10)
    assert result["status"] == "ok"
    h21, h126 = result["horizons"]
    assert h21["ic_mean"] == pytest.approx(1.0)
    assert h21["rank_ic_mean"] == pytest.approx(1.0)
    assert h21["top_minus_bottom"] > 0
    assert len(h21["quantile_mean_returns"]) == 5
    # Decaimiento: a 126 días la señal no dice nada.
    assert h126["ic_mean"] is None or abs(h126["ic_mean"]) < 0.01


def test_factor_validation_rejects_lookahead_and_thin_dates():
    obs = _panel(n_dates=1, n_names=20)
    for row in obs:
        row["entry_date"] = row["signal_date"]  # entrada en t: fuga
    result = validate_factor(obs, quantiles=5, min_names=10)
    assert result["rejected"]["lookahead"] == 20
    assert result["status"] == "insufficient_data"

    thin = validate_factor(_panel(n_dates=2, n_names=6), quantiles=5, min_names=10)
    assert thin["status"] == "insufficient_data"


# --- 7: asignador DCA hacia pesos objetivo -----------------------------------


def test_allocator_goes_to_deficit_first():
    result = allocate_contribution_to_targets(
        [
            {"label": "AAA", "current_value": Decimal("800"), "target_pct": 50},
            {"label": "BBB", "current_value": Decimal("200"), "target_pct": 50},
        ],
        current_total=Decimal("1000"),
        contribution=Decimal("200"),
    )
    # Tras aportar: total 1200, deseado 600/600. AAA ya pesa de más: todo a BBB.
    assert result["allocations"] == [
        {
            "label": "BBB",
            "amount_base": 200.0,
            "current_pct": 20.0,
            "target_pct": 50.0,
            "deficit_base": 400.0,
        }
    ]
    assert result["unallocated_base"] == 0.0


def test_allocator_unallocated_when_targets_full_and_min_trade():
    full = allocate_contribution_to_targets(
        [{"label": "AAA", "current_value": Decimal("1000"), "target_pct": 50}],
        current_total=Decimal("1000"),
        contribution=Decimal("100"),
    )
    assert full["allocations"] == []
    assert full["unallocated_base"] == 100.0

    small = allocate_contribution_to_targets(
        [
            {"label": "AAA", "current_value": Decimal("0"), "target_pct": 90},
            {"label": "BBB", "current_value": Decimal("0"), "target_pct": 10},
        ],
        current_total=Decimal("1000"),
        contribution=Decimal("100"),
        min_trade=Decimal("50"),
    )
    # BBB recibiría ~10 (< mínimo): se retira y AAA se queda la cuota.
    assert [a["label"] for a in small["allocations"]] == ["AAA"]
    assert small["allocations"][0]["amount_base"] == pytest.approx(100.0, abs=0.01)
