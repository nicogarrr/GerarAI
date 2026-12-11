"""Total losses count only when the underlying NAV interval is verified."""

from datetime import date
from decimal import Decimal

from app.models import PortfolioDailySnapshot
from app.services.tearsheet_service import compute_metrics, latest_continuous_returns


def _row(day: int, daily_return: str | None, *, coverage: str = "1", nav: str = "100", flow: str = "0"):
    return PortfolioDailySnapshot(
        snapshot_date=date(2026, 12, day), daily_return=Decimal(daily_return) if daily_return is not None else None,
        pricing_coverage=Decimal(coverage), total_value_base=Decimal(nav), net_external_flow_base=Decimal(flow),
        source="market_refresh", base_currency="USD",
        metadata_={"flow_window": "after_previous_snapshot_through_as_of",
                   "ambiguous_external_flows": [], "unvalued_intermediate_flows": 0},
    )


def test_unverified_zero_nav_breaks_the_continuous_segment():
    history = [_row(1, None), _row(2, "0.01"), _row(3, "0.02"), _row(4, "-1", coverage="0", nav="0"),
               _row(5, "0.01"), _row(6, "0.015")]
    returns, qualification = latest_continuous_returns(history)
    assert returns == [0.01, 0.015]
    assert qualification["series_breaks"] == 1
    assert qualification["end_date"] == "2026-12-06"


def test_verified_total_loss_after_flows_is_kept_and_drawdown_is_full_loss():
    history = [_row(1, None), _row(2, "-0.05", nav="95"), _row(3, "-1", nav="40", flow="40")]
    returns, qualification = latest_continuous_returns(history)
    assert returns == [-0.05, -1.0]
    assert qualification["series_breaks"] == 0
    assert compute_metrics(returns)["max_drawdown"] == -1.0


def test_non_reconciling_or_ambiguous_total_loss_does_not_pass():
    for invalid in (_row(3, "-1", nav="25", flow="0"), _row(3, "-1", nav="0")):
        invalid.metadata_ = {**invalid.metadata_, "ambiguous_external_flows": invalid.total_value_base == 0}
        returns, _ = latest_continuous_returns([_row(1, None), _row(2, "-0.05"), invalid])
        assert returns == [-0.05]


def test_ordinary_negative_returns_are_kept():
    returns, _ = latest_continuous_returns([_row(1, None), _row(2, "-0.05"), _row(3, "-0.5"), _row(4, "0.03")])
    assert returns == [-0.05, -0.5, 0.03]


def test_flow_window_marker_alone_does_not_prove_complete_nav_interval():
    for metadata_change in ({"unvalued_intermediate_flows": 1}, {"unvalued_intermediate_flows": False},
                            {"unvalued_intermediate_flows": None}, {"ambiguous_external_flows": None}, {"ambiguous_external_flows": False},
                            {"ambiguous_external_flows": 0}, {"ambiguous_external_flows": [42]}):
        invalid = _row(3, "-1", nav="0")
        invalid.metadata_ = {**invalid.metadata_, **metadata_change}
        returns, _ = latest_continuous_returns([_row(1, None), _row(2, "-0.05"), invalid])
        assert returns == [-0.05]
