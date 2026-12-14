from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from app.services import paper_execution as pe

EXEC_TIME = datetime(2026, 11, 27, 16, tzinfo=UTC)  # XNYS early-close day
SECOND = timedelta(seconds=1)
STOCK = pe.Instrument("EXAMPLE", "XNYS", "USD", D("0.01"))
ORDER = pe.StockOrder(STOCK, "buy", 4, EXEC_TIME - 2 * SECOND)
BOOK = pe.SyntheticBookSnapshot(
    STOCK, EXEC_TIME - SECOND, EXEC_TIME, "synthetic", "active", "offline fixture",
    D("99.98"), D("100.02"), 100, 20,
)
POLICY = pe.Assumptions(D("1.25"), D(5), D(1), D("0.5"), 5 * SECOND)


def run(order=ORDER, snapshot=BOOK, *, at=EXEC_TIME, policy=POLICY):
    return pe.simulate_stock_execution(order, snapshot, at=at, assumptions=policy)


def test_buy_uses_ask_carries_cost_provenance_and_does_not_double_count_spread():
    result = run()
    assert result.status == "filled" and result.remaining == 0 and result.reason is None
    fill = result.fill
    assert fill.price == D("100.04")  # adverse rounding of 100.030002
    assert fill.gross_notional == D("400.16")
    assert fill.commission == D("1.45008")
    assert fill.cash_delta == D("-401.61008")
    assert (fill.spread_per_share, fill.half_spread_cost, fill.slippage_cost) == (D("0.04"), D("0.08"), D("0.08"))
    assert (fill.evidence, fill.source, fill.currency) == ("synthetic", "offline fixture", "USD")
    assert (fill.model, fill.assumptions) == ("paper-stock-synthetic-l1-v2", POLICY)
    assert (fill.observed_at, fill.available_at, fill.simulated_at) == (BOOK.observed_at, EXEC_TIME, EXEC_TIME)


def test_sell_uses_bid_and_signed_proceeds():
    result = run(replace(ORDER, side="sell"))
    fill = result.fill
    assert fill.price == D("99.97")
    assert fill.commission == D("1.44994")
    assert fill.cash_delta == D("398.43006")
    assert fill.slippage_cost == D("0.04") and fill.evidence == "synthetic"


def test_size_uses_only_opposing_depth_and_charges_only_once_on_executed_slice():
    result = run(replace(ORDER, shares=30), replace(BOOK, ask_size=19, bid_size=None))
    assert (result.status, result.remaining, result.reason) == ("partial", 21, "depth_cap")
    assert result.fill.shares == 9  # floor(19 * .5)
    assert result.fill.commission == D("1.70018")
    sell = run(replace(ORDER, side="sell", shares=60))
    assert (sell.status, sell.remaining, sell.fill.shares) == ("partial", 10, 50)


@pytest.mark.parametrize(("side", "limit", "expected"), [
    ("buy", "100.04", "filled"), ("buy", "100.02", "unfilled"),
    ("sell", "99.97", "filled"), ("sell", "99.98", "unfilled"),
])
def test_limit_is_checked_after_slippage_and_rounding(side, limit, expected):
    result = run(replace(ORDER, side=side, limit=D(limit)))
    assert result.status == expected
    if expected == "unfilled":
        assert result.fill is None and result.remaining == 4 and result.reason == "limit_not_met"


@pytest.mark.parametrize(("updates", "reason"), [
    ({"bid": None}, "no_book"), ({"ask": D("99.97")}, "no_book"),
    ({"bid": D("99.981")}, "no_book"), ({"bid": D("NaN")}, "no_book"),
    ({"ask": D("Infinity")}, "no_book"), ({"ask_size": None}, "no_depth"),
    ({"ask_size": True}, "no_depth"), ({"ask_size": -1}, "no_depth"),
    ({"ask_size": 0}, "insufficient_liquidity"), ({"ask_size": 1}, "insufficient_liquidity"),
    ({"evidence": "historical_l1"}, "unverified_quote"), ({"evidence": "live"}, "unverified_quote"),
    ({"evidence": "delayed"}, "unverified_quote"), ({"evidence": "close"}, "unverified_quote"),
    ({"evidence": "unknown"}, "unverified_quote"), ({"source": " "}, "unverified_quote"),
    ({"trading_state": "halted"}, "market_halted"), ({"trading_state": "unknown"}, "unknown_trading_state"),
    ({"available_at": EXEC_TIME + SECOND}, "lookahead"),
    ({"available_at": EXEC_TIME - 2 * SECOND}, "invalid_time"),
    ({"observed_at": ORDER.submitted_at}, "lookahead"),
    ({"observed_at": EXEC_TIME.replace(tzinfo=None)}, "invalid_time"),
    ({"instrument": replace(STOCK, currency="EUR")}, "instrument_mismatch"),
    ({"instrument": replace(STOCK, exchange="XMAD")}, "instrument_mismatch"),
])
def test_no_fill_never_carries_cash_or_partial_commission(updates, reason):
    assert run(snapshot=replace(BOOK, **updates)) == pe.Attempt("unfilled", 4, reason)


def test_input_validation_and_max_age_boundary():
    assert run(snapshot=None).reason == "no_quote"
    assert run(replace(ORDER, shares=True)).reason == "invalid_order"
    assert run(replace(ORDER, limit=D("100.009"))).reason == "invalid_order"
    assert run(replace(ORDER, submitted_at=EXEC_TIME + SECOND)).reason == "invalid_time"
    assert run(at=EXEC_TIME.replace(tzinfo=None)).reason == "invalid_time"
    assert run(policy=replace(POLICY, commission_bps=D("-1"))).reason == "invalid_assumptions"
    assert run(policy=replace(POLICY, max_depth_fraction=D("1.1"))).reason == "invalid_assumptions"
    assert run(policy=replace(POLICY, max_quote_age=timedelta(minutes=15))).reason == "invalid_assumptions"
    assert run(at=EXEC_TIME + 4 * SECOND).status == "filled"
    assert run(at=EXEC_TIME + 5 * SECOND).reason == "stale_quote"


@pytest.mark.parametrize(("mic", "stamp", "reason"), [
    ("XNYS", "2026-11-26T16:00:00Z", "outside_session"),  # US Thanksgiving
    ("XNYS", "2026-11-27T17:59:59Z", None),  # NYSE early close at 13:00 local
    ("XNYS", "2026-11-27T18:00:00Z", "outside_session"),
    ("XNYS", "2026-03-06T14:00:00Z", "outside_session"),  # before US DST
    ("XNYS", "2026-03-09T14:00:00Z", None),  # after US DST
    ("XNYS", "2026-11-29T16:00:00Z", "outside_session"),  # Sunday
    ("XMAD", "2026-03-09T08:01:00Z", None),  # Spain on winter time
    ("XLON", "2026-03-09T07:59:00Z", "outside_session"),
    ("XXXX", "2026-11-27T16:00:00Z", "no_session"),
    ("XNYS", "1900-01-03T16:00:00Z", "no_session"),
])
def test_regular_session_checks_calendar_not_weekday_heuristic(mic, stamp, reason):
    at = datetime.fromisoformat(stamp)
    stock = replace(STOCK, exchange=mic)
    order = replace(ORDER, instrument=stock, submitted_at=at - 2 * SECOND)
    book = replace(BOOK, instrument=stock, observed_at=at - SECOND, available_at=at)
    result = run(order, book, at=at)
    assert result.reason == reason
    assert result.status == ("filled" if reason is None else "unfilled")


def test_confirm_recent_snapshot_must_be_inside_session_even_if_decision_is_open():
    at = datetime.fromisoformat("2026-11-27T14:30:00Z")
    order = replace(ORDER, submitted_at=at - 2 * SECOND)
    book = replace(BOOK, observed_at=at - SECOND, available_at=at)
    assert run(order, book, at=at).reason == "outside_session"


def test_unavailable_calendar_is_not_guessed(monkeypatch):
    def unknown(_mic):
        raise ValueError("unavailable")

    monkeypatch.setattr(pe, "_calendar", unknown)
    assert run().reason == "no_session"


def test_locked_book_allows_zero_spread_without_inventing_a_cost():
    result = run(snapshot=replace(BOOK, bid=BOOK.ask), policy=replace(POLICY, slippage_bps=D(0)))
    assert result.fill.price == BOOK.ask
    assert (result.fill.half_spread_cost, result.fill.slippage_cost) == (D(0), D(0))


def test_tick_rounding_keeps_non_cent_price_increment():
    stock = replace(STOCK, currency="EUR", exchange="XMAD", tick_size=D("0.05"))
    book = replace(BOOK, instrument=stock, bid=D("99.95"), ask=D("100.05"))
    result = run(replace(ORDER, instrument=stock), book)
    assert (result.fill.price, result.fill.currency) == (D("100.10"), "EUR")
