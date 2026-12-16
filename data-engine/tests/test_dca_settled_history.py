"""La unidad y la señal DCA solo dependen de cierres asentados al corte."""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.api.routes.research_assistant import AssistantRequest
from app.models import MarketPrice
from app.services import dca_signal_service as svc
from app.services.research_assistant_service import answer
from tests.test_dca_signal_service import (
    NOW,
    PARAMS,
    FakeFetcher,
    _alerts,
    _company,
    _run,
    _state,
    _watch,
    db,  # noqa: F401
    series,
)

DAY = date(2026, 10, 27)
PREVIOUS = date(2026, 10, 26)


def _price(company, day, value, *, currency="USD", source="daily"):
    return MarketPrice(
        company_id=company.id, date=day, close=Decimal(value),
        adj_close=Decimal(value) if source == "daily" else None,
        quote_currency=currency, source=source,
    )


def _seed(db, monkeypatch, *, currency="USD"):
    monkeypatch.setattr(svc, "fetch_live_quotes", lambda _: {})
    monkeypatch.setattr(svc, "_dispatch_alert", lambda *_: {})
    company = _company(db, "DCACUT", currency=currency)
    db.add_all(_price(company, r.day, 100, currency=currency) for r in series(100))
    db.add(_price(company, PREVIOUS, 100, currency=currency))
    _watch(db, company.ticker)
    return company


@pytest.mark.parametrize(
    ("day", "now", "unit"),
    [
        (date(2026, 10, 28), NOW, "EUR"),
        (DAY, datetime(2026, 10, 27, 20, 29, tzinfo=UTC), "EUR"),
        (DAY, datetime(2026, 10, 27, 20, 29, tzinfo=UTC), "GBP"),
    ],
)
def test_ineligible_row_cannot_set_currency_of_previous_closes(db, monkeypatch, day, now, unit):
    company = _seed(db, monkeypatch, currency="GBp")
    db.add(_price(company, day, 1, currency=unit))
    db.commit()

    summary = svc.evaluate_watchlist(db, fetcher=FakeFetcher(), now=now, params=PARAMS)

    assert summary["evaluated"] == 1
    state = _state(db, company.ticker)
    assert (state.close, state.currency, state.signal_date) == (100, "GBp", PREVIOUS)


@pytest.mark.parametrize("source", ["yahoo_finance_intraday", "SPOT", "provider_Quote"])
def test_snapshot_cannot_create_false_level_change_or_alert(db, monkeypatch, source):
    company = _seed(db, monkeypatch)
    _run(db, FakeFetcher())
    db.add(_price(company, DAY, 50, source=source))
    db.commit()

    summary = _run(db, FakeFetcher())

    assert summary["evaluated"] == 1
    state = _state(db, company.ticker)
    assert (state.level, state.close, state.signal_date, len(_alerts(db))) == (1, 100, PREVIOUS, 0)
    assert not summary["alerted"]


@pytest.mark.parametrize("value", ["0", "Infinity"])
def test_invalid_close_cannot_set_currency(db, monkeypatch, value):
    company = _seed(db, monkeypatch, currency="GBp")
    db.add(_price(company, DAY, value, currency="EUR"))
    db.commit()

    _run(db, FakeFetcher())

    state = _state(db, company.ticker)
    assert (state.close, state.currency, state.signal_date) == (100, "GBp", PREVIOUS)


@pytest.mark.parametrize("value", ["-10", "Infinity"])
def test_invalid_adjustment_keeps_valid_close_as_unadjusted(db, monkeypatch, value):
    company = _seed(db, monkeypatch)
    row = _price(company, DAY, 100)
    row.adj_close = Decimal(value)
    db.add(row)
    db.commit()

    _run(db, FakeFetcher())

    state = _state(db, company.ticker)
    assert svc._db_history(db, company).rows[-1].adj_close is None
    assert (state.level, state.close, state.signal_date) == (1, 100, DAY)
    assert not _alerts(db)


def test_real_close_at_boundary_still_changes_level(db, monkeypatch):
    company = _seed(db, monkeypatch)
    _run(db, FakeFetcher())
    db.add(_price(company, DAY, 50))
    db.commit()

    svc.evaluate_watchlist(
        db, fetcher=FakeFetcher(), now=datetime(2026, 10, 27, 20, 30, tzinfo=UTC), params=PARAMS,
    )

    state = _state(db, company.ticker)
    assert (state.level, state.close, state.signal_date) == (4, 50, DAY)
    assert len(_alerts(db)) == 1


@pytest.mark.parametrize("fallback", [False, True])
def test_explicit_earlier_cutoff_applies_before_bars(db, monkeypatch, fallback):
    company = _seed(db, monkeypatch)
    db.add(_price(company, DAY, 50))
    db.commit()
    fetcher = FakeFetcher()
    if not fallback:
        fetcher.set(company.ticker, [*series(100), svc.PriceRow(PREVIOUS, 100), svc.PriceRow(DAY, 50)])

    svc.evaluate_watchlist(db, fetcher=fetcher, now=NOW, today=PREVIOUS, params=PARAMS)

    state = _state(db, company.ticker)
    assert (state.level, state.close, state.signal_date) == (1, 100, PREVIOUS)


def test_research_assistant_uses_same_eligible_history_without_writing(db):
    company = _company(db, "DCACUT")
    for row in series(100, end=(2024, 10)):
        db.add(_price(company, row.day, 100))
    db.add(_price(company, date(2024, 10, 16), 50, source="spot"))
    db.add(_price(company, date(2099, 1, 1), 200, currency="EUR"))
    db.commit()

    result = answer(db, AssistantRequest(mode="guide", ticker=company.ticker, question="Nivel DCA DCACUT"))

    assert result["status"] == "answered"
    assert result["citations"][0]["as_of"] == "2024-10-15"
    assert "100.00 USD" in result["answer"]
    assert result["writeback"] is False
