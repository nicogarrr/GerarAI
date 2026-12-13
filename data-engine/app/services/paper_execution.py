"""Synthetic-only single-snapshot stock execution. No orders or account writes."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal, localcontext
from typing import Literal

from app.services.market_calendar import SUPPORTED_EXCHANGES, _calendar

MODEL = "paper-stock-synthetic-l1-v2"
BPS = Decimal(10_000)
_MAX_PRICE = Decimal(1_000_000_000)
_MAX_SHARES = 1_000_000_000


@dataclass(frozen=True)
class Instrument:
    """Resolved stock and quotation currency, without inferring either from a ticker."""

    symbol: str
    exchange: str  # explicit MIC, e.g. XNYS
    currency: str  # denomination used by prices and fees, e.g. USD
    tick_size: Decimal


@dataclass(frozen=True)
class StockOrder:
    instrument: Instrument
    side: Literal["buy", "sell"]
    shares: int
    submitted_at: datetime
    limit: Decimal | None = None  # None = market order for this attempt


@dataclass(frozen=True)
class SyntheticBookSnapshot:
    """Invented scenario. Never relabel a market quote as a synthetic book."""

    instrument: Instrument
    observed_at: datetime  # hypothetical exchange timestamp
    available_at: datetime  # first time replay could see this book
    evidence: Literal["synthetic"]
    # Scenario assumption between observation and decision, not a market fact.
    trading_state: Literal["active", "halted", "unknown"]
    source: str  # scenario identifier
    bid: Decimal | None
    ask: Decimal | None
    bid_size: int | None
    ask_size: int | None


@dataclass(frozen=True)
class Assumptions:
    """All required and versioned in every fill, never broker fees or market facts."""

    commission_flat: Decimal  # quote currency per executed slice
    commission_bps: Decimal  # on executed notional only
    slippage_bps: Decimal  # adverse price movement from bid/ask, not from midpoint
    max_depth_fraction: Decimal  # 0 < fraction <= 1 of opposite displayed depth
    max_quote_age: timedelta  # within (0, 60s], includes any receipt lag


@dataclass(frozen=True)
class Fill:
    side: Literal["buy", "sell"]
    shares: int
    price: Decimal
    currency: str
    gross_notional: Decimal
    commission: Decimal
    cash_delta: Decimal  # buy negative; sell proceeds less commission
    spread_per_share: Decimal  # quoted full spread, informational only
    half_spread_cost: Decimal  # executed quantity vs midpoint before slippage
    slippage_cost: Decimal  # adverse difference incl. tick rounding
    observed_at: datetime
    available_at: datetime
    simulated_at: datetime
    evidence: Literal["synthetic"]
    source: str
    assumptions: Assumptions
    model: Literal["paper-stock-synthetic-l1-v2"] = MODEL


Reason = Literal[
    "invalid_order", "invalid_assumptions", "invalid_time", "no_quote",
    "instrument_mismatch", "no_session", "outside_session", "unverified_quote",
    "market_halted", "unknown_trading_state", "lookahead", "stale_quote", "no_book",
    "no_depth", "insufficient_liquidity", "limit_not_met", "depth_cap",
]


@dataclass(frozen=True)
class Attempt:
    status: Literal["filled", "partial", "unfilled"]
    remaining: int
    reason: Reason | None = None
    fill: Fill | None = None


def _clean_time(value: datetime) -> datetime | None:
    try:
        if isinstance(value, datetime) and value.utcoffset() is not None:
            return value.astimezone(UTC)
    except (TypeError, ValueError, OverflowError):
        pass
    return None


def _decimal(value: Decimal | None, low: Decimal, high: Decimal) -> bool:
    return (
        isinstance(value, Decimal) and value.is_finite() and low <= value <= high
        and value.as_tuple().exponent >= -8
    )


def _valid_shares(value: int | None, minimum: int) -> bool:
    return type(value) is int and minimum <= value <= _MAX_SHARES


def _session_status(exchange: str, observed: datetime, decision: datetime) -> Reason | None:
    if exchange not in SUPPORTED_EXCHANGES:
        return "no_session"
    try:
        calendar = _calendar(exchange)
        day = decision.astimezone(calendar.tz).date()
        if day < calendar.first_session.date() or day > calendar.last_session.date():
            return "no_session"
        if not calendar.is_session(day.isoformat()):
            return "outside_session"
        opened = calendar.session_open(day.isoformat()).to_pydatetime()
        closed = calendar.session_close(day.isoformat()).to_pydatetime()
        if not opened <= observed <= decision < closed:
            return "outside_session"
        # Some exchanges have intra-session breaks; require both timestamps to
        # be in the same uninterrupted interval, never picture a continuous book.
        if calendar.session_has_break(day.isoformat()):
            break_start = calendar.session_break_start(day.isoformat())
            break_end = calendar.session_break_end(day.isoformat())
            if not (decision < break_start or observed >= break_end):
                return "outside_session"
    except (ImportError, TypeError, ValueError, OverflowError, KeyError):
        return "no_session"
    return None


def simulate_stock_execution(
    order: StockOrder, snapshot: SyntheticBookSnapshot | None, *, at: datetime, assumptions: Assumptions,
) -> Attempt:
    """Attempt once, regular session only, no remainder queue or shared book.

    Never pass observed book data, even historical level 1. Quote-time market
    status does not establish decision-time status or the absence of an
    intervening halt/resume. Scenario state is an explicit assumption only.
    Calling repeatedly on the same snapshot would reuse depth; this pure
    preview must not be a multi-order replay. No margin or accounting effects.
    """
    remaining = order.shares if _valid_shares(order.shares, 1) else 0

    def no_fill(reason: Reason) -> Attempt:
        return Attempt("unfilled", remaining, reason)

    instrument = order.instrument
    tick = instrument.tick_size
    if (
        not remaining or order.side not in {"buy", "sell"} or not instrument.symbol.strip()
        or len(instrument.currency) != 3 or not instrument.currency.isascii()
        or not instrument.currency.isalpha() or not instrument.currency.isupper()
        or not _decimal(tick, Decimal("0.00000001"), _MAX_PRICE)
        or (order.limit is not None and not _decimal(order.limit, tick, _MAX_PRICE))
    ):
        return no_fill("invalid_order")
    with localcontext() as ctx:
        ctx.prec = 48
        if order.limit is not None and order.limit % tick:
            return no_fill("invalid_order")
        if (
            not isinstance(assumptions.max_quote_age, timedelta)
            or not timedelta(0) < assumptions.max_quote_age <= timedelta(seconds=60)
            or not _decimal(assumptions.max_depth_fraction, Decimal("0.00000001"), Decimal(1))
            or not _decimal(assumptions.commission_flat, Decimal(0), _MAX_PRICE)
            or not _decimal(assumptions.commission_bps, Decimal(0), Decimal(1000))
            or not _decimal(assumptions.slippage_bps, Decimal(0), Decimal(1000))
        ):
            return no_fill("invalid_assumptions")
        decision, submitted = _clean_time(at), _clean_time(order.submitted_at)
        if decision is None or submitted is None or submitted > decision:
            return no_fill("invalid_time")
        if snapshot is None:
            return no_fill("no_quote")
        if snapshot.instrument != instrument:
            return no_fill("instrument_mismatch")
        if snapshot.evidence != "synthetic" or not snapshot.source.strip():
            return no_fill("unverified_quote")
        observed, available = _clean_time(snapshot.observed_at), _clean_time(snapshot.available_at)
        if observed is None or available is None or available < observed:
            return no_fill("invalid_time")
        if observed <= submitted or available > decision:
            return no_fill("lookahead")
        if decision - observed > assumptions.max_quote_age:
            return no_fill("stale_quote")
        if reason := _session_status(instrument.exchange, observed, decision):
            return no_fill(reason)
        if snapshot.trading_state != "active":
            return no_fill("market_halted" if snapshot.trading_state == "halted" else "unknown_trading_state")
        bid, ask = snapshot.bid, snapshot.ask
        if (
            bid is None or ask is None or not _decimal(bid, tick, _MAX_PRICE)
            or not _decimal(ask, tick, _MAX_PRICE) or ask < bid or bid % tick or ask % tick
        ):
            return no_fill("no_book")
        buy = order.side == "buy"
        depth = snapshot.ask_size if buy else snapshot.bid_size
        if depth is None or not _valid_shares(depth, 0):
            return no_fill("no_depth")
        capacity = int(depth * assumptions.max_depth_fraction)
        if not capacity:
            return no_fill("insufficient_liquidity")
        shares = min(remaining, capacity)
        touch = ask if buy else bid
        sign = 1 if buy else -1
        slipped = touch * (1 + sign * assumptions.slippage_bps / BPS)
        rounding = ROUND_CEILING if buy else ROUND_FLOOR
        price = (slipped / tick).to_integral_value(rounding=rounding) * tick
        if not tick <= price <= _MAX_PRICE:
            return no_fill("no_book")
        if order.limit is not None and sign * (price - order.limit) > 0:
            return no_fill("limit_not_met")
        notional = price * shares
        commission = assumptions.commission_flat + notional * assumptions.commission_bps / BPS
        spread = ask - bid
        fill = Fill(
            order.side, shares, price, instrument.currency, notional, commission,
            -sign * notional - commission, spread, spread * shares / 2,
            sign * (price - touch) * shares, observed, available, decision, snapshot.evidence,
            snapshot.source, assumptions,
        )
        remaining -= shares
        if remaining:
            return Attempt("partial", remaining, "depth_cap", fill)
        return Attempt("filled", 0, fill=fill)
