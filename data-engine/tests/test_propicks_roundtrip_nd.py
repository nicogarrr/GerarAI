"""Guarda de ticks ida-y-vuelta: un precio ausente es N/D (None), nunca 0."""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.services.propicks_price_service import (
    PriceBar,
    _bar_price,
    _drop_roundtrip_ticks,
)


def _bar(i, close, adj=None):
    return PriceBar(
        day=date(2026, 1, 1) + timedelta(days=i),
        close=None if close is None else Decimal(str(close)),
        adj_close=Decimal("0") if adj is None else Decimal(str(adj)),
        volume=None,
    )


def _days(bars):
    return [b.day.day for b in bars]


@pytest.mark.parametrize("close", [None, 0, Decimal("0")])
def test_bar_price_without_a_price_is_nd_not_zero(close):
    price = _bar_price(_bar(0, close, adj=0))
    assert price is None
    assert price != 0.0


def test_bar_price_prefers_adjusted_close_then_close():
    assert _bar_price(_bar(0, 10, adj=9.5)) == pytest.approx(9.5)
    assert _bar_price(_bar(0, 10, adj=0)) == pytest.approx(10.0)


def test_roundtrip_tick_is_still_dropped():
    bars = [_bar(i, p) for i, p in enumerate([100, 0.001, 100, 100])]
    assert _days(_drop_roundtrip_ticks(bars, ticker="T")) == [1, 3, 4]


def test_bar_without_price_is_kept_and_never_used_as_base_or_return():
    # 100 -> N/D -> 100: la barra sin precio no es un tick demostrable
    bars = [_bar(i, p) for i, p in enumerate([100, None, 100, 100])]
    assert _days(_drop_roundtrip_ticks(bars, ticker="T")) == [1, 2, 3, 4]


def test_nd_base_disables_filtering_of_the_next_bar():
    bars = [_bar(i, p) for i, p in enumerate([None, 100, 0.001, 100, 100])]
    assert _days(_drop_roundtrip_ticks(bars, ticker="T")) == [1, 2, 4, 5]


def test_nd_inside_the_recovery_window_stops_the_search():
    # 100 -> 0.001 -> N/D -> 100: sin ratio demostrable para el N/D, se conserva todo
    bars = [_bar(i, p) for i, p in enumerate([100, 0.001, None, 100, 100])]
    assert _days(_drop_roundtrip_ticks(bars, ticker="T")) == [1, 2, 3, 4, 5]
