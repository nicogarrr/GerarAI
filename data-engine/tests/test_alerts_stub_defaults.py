"""_is_unverified_stub: valores ausentes cuentan como «sin verificar»."""

from types import SimpleNamespace

import pytest

from app.api.routes.alerts import _is_unverified_stub


def _co(**kw):
    base = {"name": "ZZZZ", "ticker": "ZZZZ", "exchange": "UNKNOWN", "company_type": "research_candidate"}
    return SimpleNamespace(**{**base, **kw})


@pytest.mark.parametrize("exchange", ["UNKNOWN", "unknown", " Unknown ", None, ""])
def test_missing_or_unknown_exchange_counts_as_unknown(exchange):
    assert _is_unverified_stub(_co(exchange=exchange)) is True


def test_name_is_compared_case_and_space_insensitively_and_none_is_empty():
    assert _is_unverified_stub(_co(name=" zzzz ")) is True
    assert _is_unverified_stub(_co(name=None)) is False  # sin nombre != ticker
    assert _is_unverified_stub(_co(name="Zeta Corp")) is False


@pytest.mark.parametrize("field,value", [("exchange", "NASDAQ"), ("company_type", "holding")])
def test_any_verified_field_means_not_a_stub(field, value):
    assert _is_unverified_stub(_co(**{field: value})) is False


def test_ticker_none_is_compared_as_empty_name():
    assert _is_unverified_stub(_co(name=None, ticker=None)) is True
    assert _is_unverified_stub(_co(name="", ticker=None)) is True
    assert _is_unverified_stub(_co(name="X", ticker=None)) is False


def test_ticker_is_compared_case_insensitively():
    assert _is_unverified_stub(_co(name="ZZZZ", ticker="zzzz")) is True
    assert _is_unverified_stub(_co(name="zzzz", ticker="ZZZZ")) is True
    assert _is_unverified_stub(_co(name="ZZZZ", ticker=" zzzz ")) is True
