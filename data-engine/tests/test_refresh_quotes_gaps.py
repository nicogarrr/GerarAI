"""Huecos de #6107: POST /refresh-quotes con ValueError y barra con divisa ajena.

- routes/portfolio.refresh_portfolio_quotes: un ValueError del servicio (p. ej.
  sin contexto de tenant) se traduce en HTTP 400 con el mensaje, no en 500.
- market_refresh_service: barra existente sin divisa (legacy) cuya divisa nueva
  NO coincide con la de la empresa: no se backfillea quote_currency, no se toca
  el cierre y se informa ``incompatible_bar_unit``.
"""

from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import app.api.routes.portfolio as portfolio_route
from app.models.entities import Base, Company, MarketPrice, Position, Tenant
from app.services.market_refresh_service import MarketRefreshService, PriceObservation

DAY = date(2026, 11, 27)


@pytest.fixture
def db():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    tenant = Tenant(external_id="refresh-gaps", name="refresh-gaps")
    session.add(tenant)
    session.commit()
    session.info["tenant_id"] = tenant.id
    yield session
    session.close()
    engine.dispose()


def _company(db, ticker, currency="USD"):
    company = Company(ticker=ticker, name=ticker, exchange="NASDAQ", currency=currency,
                      sector="Tech", industry="Tech", company_type="holding",
                      valuation_model="unassigned", special_sources=[], special_risks=[],
                      factor_tags=[])
    db.add(company)
    db.commit()
    return company


# --- routes/portfolio.py: ValueError -> 400 ---------------------------------

def test_refresh_quotes_value_error_becomes_400_with_message(db, monkeypatch):
    company = _company(db, "AAPL")
    db.add(Position(company_id=company.id, tenant_id=db.info["tenant_id"], quantity=1))
    db.commit()

    class Boom:
        async def refresh(self, db, *, companies):
            raise ValueError("Tenant context is required for market refresh")

    monkeypatch.setattr(portfolio_route, "MarketRefreshService", lambda: Boom())
    monkeypatch.setattr("app.services.async_bridge.run_from_any_context",
                        lambda coro: asyncio.run(coro))
    with pytest.raises(HTTPException) as exc:
        portfolio_route.refresh_portfolio_quotes(db)
    assert exc.value.status_code == 400
    assert exc.value.detail == "Tenant context is required for market refresh"


# --- market_refresh_service: divisa de la barra distinta de la empresa -------

class _Prices:
    def __init__(self, observation):
        self.observation = observation

    async def fetch(self, companies, *, as_of):
        return {self.observation.ticker: self.observation}, []


class _NoFx:
    async def fetch(self, *a, **kw):
        raise RuntimeError("fx no disponible en este test")


def _refresh(db, company, observation):
    service = MarketRefreshService(price_provider=_Prices(observation), fx_provider=_NoFx())
    return asyncio.run(service.refresh(db, companies=[company], as_of=DAY))


def _legacy_bar(db, company, quote_currency=None):
    bar = MarketPrice(company_id=company.id, date=DAY, open=Decimal("100"), high=Decimal("101"),
                      low=Decimal("99"), close=Decimal("100"), adj_close=Decimal("100"),
                      volume=1000, source="fmp", quote_currency=quote_currency)
    db.add(bar)
    db.commit()
    return bar


def test_legacy_bar_with_foreign_currency_is_not_backfilled_nor_overwritten(db):
    company = _company(db, "AAPL", currency="USD")
    bar = _legacy_bar(db, company)  # fila legacy sin divisa
    observation = PriceObservation(ticker="AAPL", price=Decimal("250"), price_date=DAY,
                                   source="yfinance", quote_currency="EUR")
    result = _refresh(db, company, observation)
    db.refresh(bar)
    assert bar.quote_currency is None
    assert bar.close == Decimal("100") and bar.source == "fmp"
    prices = next(stage for stage in result["stages"] if stage["name"] == "update_prices")
    assert prices["errors"] == [{"ticker": "AAPL", "reason": "incompatible_bar_unit"}]


def test_legacy_bar_with_matching_currency_is_backfilled(db):
    company = _company(db, "AAPL", currency="USD")
    bar = _legacy_bar(db, company)
    observation = PriceObservation(ticker="AAPL", price=Decimal("250"), price_date=DAY,
                                   source="yfinance", quote_currency="USD")
    _refresh(db, company, observation)
    db.refresh(bar)
    assert bar.quote_currency == "USD" and bar.close == Decimal("250")
