"""Serie canónica de cierre: alertas y research no mezclan series.

Caso genérico (sin ticker real): la fila de ``market_prices`` de un día la
escriben la barra oficial OHLCV (yfinance, con adj_close) y fotos spot de
proveedor (FMP/Finnhub/Yahoo intradía, sin adj_close). Antes una foto spot
pisaba la barra oficial del mismo día —close spot, adj_close oficial, fuente
spot—, la serie oficial perdía esa fecha y la alerta evaluaba la foto
rotulándola «cierre». Y tras un split efectivo sin cierre posterior, la
alerta comparaba un cierre de base desconocida contra el umbral mientras la
serie de velas de la ficha ya iba en base nueva.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, CorporateAction, MarketPrice, ResearchAlert
from app.services.alert_rule_service import AlertRuleService
from app.services.canonical_close import (
    bare_ticker_spot_allowed,
    close_basis,
    is_official_close_source,
    spot_symbol_matches,
)
from app.services.financial_ingestion_service import FinancialIngestionService


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db: Session) -> Company:
    company = Company(
        ticker="GENX", name="Generic Co", exchange="NASDAQ", currency="USD",
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _price(db, company, *, day, close, adj=None, source="yfinance"):
    row = MarketPrice(
        company_id=company.id, date=day, open=Decimal(close), high=Decimal(close),
        low=Decimal(close), close=Decimal(close),
        adj_close=None if adj is None else Decimal(adj),
        quote_currency="USD", source=source,
    )
    db.add(row)
    db.commit()
    return row


def test_close_basis_declares_official_vs_spot():
    assert close_basis("yfinance") == "official_close"
    assert close_basis("FMP") == "spot_quote"
    assert close_basis("Finnhub") == "spot_quote"
    assert close_basis("yahoo_finance_intraday") == "spot_quote"
    assert close_basis(None) == "spot_quote"
    assert is_official_close_source("yfinance") is True
    assert is_official_close_source("FMP") is False
    assert is_official_close_source(None) is False


def test_alert_observation_declares_official_series(db):
    company = _company(db)
    _price(db, company, day=date.today(), close="50", adj="50")
    rule = AlertRuleService().create(db, company, rule_type="price_above", operator=">", value=40)

    result = AlertRuleService().evaluate(db, rule)

    assert result["observation"]["basis"] == "official_close"
    assert result["observation"]["source"] == "yfinance"
    assert Decimal(result["observed"]) == Decimal("50")


def test_alert_observation_declares_spot_series(db):
    # Solo hay foto spot: se evalúa, pero declarada como foto, no como cierre
    # oficial de la serie canónica que muestra la ficha.
    company = _company(db)
    _price(db, company, day=date.today(), close="50", adj=None, source="FMP")
    rule = AlertRuleService().create(db, company, rule_type="price_above", operator=">", value=40)

    result = AlertRuleService().evaluate(db, rule)

    assert result["observation"]["basis"] == "spot_quote"
    assert result["observation"]["source"] == "FMP"


@pytest.mark.parametrize("adjusted", [None, "49.5"])
def test_fmp_spot_cannot_overwrite_official_close(db, adjusted):
    company = _company(db)
    day = date(2026, 9, 25)
    bar = _price(db, company, day=day, close="50", adj=adjusted)
    bar.open, bar.high, bar.low, bar.volume = 48, 52, 46, 123
    db.commit()

    class _Fmp:
        async def quote(self, ticker):
            ts = int(datetime(day.year, day.month, day.day, 20, tzinfo=UTC).timestamp())
            return [{"symbol": ticker, "price": 23.02, "timestamp": ts, "volume": 10, "currency": "USD"}]

    asyncio.run(
        FinancialIngestionService()._add_spot_price(db, company, _Fmp(), company.ticker)
    )
    db.commit()

    row = db.scalars(select(MarketPrice).where(MarketPrice.company_id == company.id)).one()
    assert (row.open, row.high, row.low, row.close, row.volume) == (48, 52, 46, 50, 123)
    assert row.adj_close == (Decimal(adjusted) if adjusted is not None else None)
    assert row.source == "yfinance" and row.quote_currency == "USD"
    assert close_basis(row.source) == "official_close"


def test_spot_writer_updates_spot_row(db):
    company = _company(db)
    today = date(2026, 12, 17)
    _price(db, company, day=today, close="48", adj=None, source="FMP")

    class _Fmp:
        async def quote(self, ticker):
            ts = int(datetime(today.year, today.month, today.day, 20, tzinfo=UTC).timestamp())
            return [{"symbol": ticker, "price": 51, "timestamp": ts, "volume": 10, "currency": "USD"}]

    asyncio.run(
        FinancialIngestionService()._add_spot_price(db, company, _Fmp(), company.ticker)
    )
    db.commit()

    row = db.scalar(select(MarketPrice).where(MarketPrice.company_id == company.id))
    assert row.close == Decimal("51")
    assert row.source == "FMP" and row.adj_close is None
    assert close_basis(row.source) == "spot_quote"


@pytest.mark.parametrize("official_source", [
    "yfinance", "  YFINANCE  ", "\tYfInAnCe\t", "\r\n yfinance\v\f", "\u00a0yfinance\u2009\u3000",
    "\x1cyfinance\x1f", "\u2028YFINANCE\u205f",
])
def test_fmp_spot_cannot_clobber_a_bar_promoted_after_its_local_read(db, official_source):
    company = _company(db)
    day = date(2026, 9, 25)
    stale_spot = _price(db, company, day=day, close="48", source="FMP")
    assert stale_spot.source == "FMP"
    # Simulate an official write already visible to SQL, but not to the
    # cached ORM instance used by the earlier spot read.
    db.execute(update(MarketPrice).where(MarketPrice.id == stale_spot.id).values(
        close=50, adj_close=None, volume=123, source=official_source,
    ).execution_options(synchronize_session=False))
    assert stale_spot.source == "FMP"

    class _Fmp:
        async def quote(self, ticker):
            return [{"symbol": ticker, "price": 51, "volume": 999, "currency": "USD",
                     "timestamp": int(datetime(2026, 9, 25, 20, tzinfo=UTC).timestamp())}]

    asyncio.run(FinancialIngestionService()._add_spot_price(db, company, _Fmp(), company.ticker))
    db.commit()
    assert close_basis(official_source) == "official_close"
    assert (stale_spot.close, stale_spot.adj_close, stale_spot.volume, stale_spot.source) == (50, None, 123, official_source)


def test_split_after_last_close_abstains_price_alert(db):
    # Split 2:1 efectivo hoy, último cierre guardado ayer en base vieja (100).
    # La serie de velas ya cotiza en base nueva (~50): comparar 100 con el
    # umbral 60 dispararía por el ratio, no por el precio.
    company = _company(db)
    today = date.today()
    _price(db, company, day=today - timedelta(days=1), close="100", adj="100")
    db.add(CorporateAction(
        company_id=company.id, action_type="split", effective_date=today,
        ratio=Decimal("2"), description="split 2:1",
    ))
    db.commit()
    rule = AlertRuleService().create(db, company, rule_type="price_above", operator=">", value=60)

    result = AlertRuleService().evaluate(db, rule)

    assert result["status"] == "skipped_split_basis_unknown"
    assert result["matched"] is False
    assert result["observed"] is None
    assert result["observation"]["status"] == "split_basis_unknown"
    assert db.query(ResearchAlert).count() == 0


def test_post_split_close_evaluates_normally(db):
    company = _company(db)
    today = date.today()
    _price(db, company, day=today - timedelta(days=1), close="100", adj="50")
    _price(db, company, day=today, close="52", adj="52")
    db.add(CorporateAction(
        company_id=company.id, action_type="split", effective_date=today,
        ratio=Decimal("2"), description="split 2:1",
    ))
    db.commit()
    rule = AlertRuleService().create(db, company, rule_type="price_below", operator="<", value=60)

    result = AlertRuleService().evaluate(db, rule)

    assert result["status"] == "triggered"
    assert Decimal(result["observed"]) == Decimal("52")


def test_split_after_last_close_abstains_unadjusted_change(db):
    # price_change sin adj_close en ambas filas: el cociente mezclaría bases.
    company = _company(db)
    today = date.today()
    _price(db, company, day=today - timedelta(days=2), close="100", adj=None, source="FMP")
    _price(db, company, day=today - timedelta(days=1), close="102", adj=None, source="FMP")
    db.add(CorporateAction(
        company_id=company.id, action_type="split", effective_date=today,
        ratio=Decimal("2"), description="split 2:1",
    ))
    db.commit()
    rule = AlertRuleService().create(db, company, rule_type="price_change", operator=">", value=1)

    result = AlertRuleService().evaluate(db, rule)

    assert result["status"] == "skipped_split_basis_unknown"
    assert result["matched"] is False
    assert db.query(ResearchAlert).count() == 0


def test_bare_ticker_spot_only_for_us_listings():
    # La foto FMP/Finnhub resuelve el ticker pelado en EE. UU.: para un
    # listado no-US es el gemelo o el ADR (74) y no el cierre de la ficha
    # (25). Misma guarda en refresco e ingesta (canonical_close).
    assert bare_ticker_spot_allowed("GENX", "NASDAQ", "USD") is True
    assert bare_ticker_spot_allowed("BRK.B", "NYSE", "USD") is True
    assert bare_ticker_spot_allowed("GENX", "UNKNOWN", "USD") is True
    assert bare_ticker_spot_allowed("GENX.MC", "BME", "EUR") is False
    assert bare_ticker_spot_allowed("GENX.MC", "UNKNOWN", "USD") is False
    assert bare_ticker_spot_allowed("GENX", "NASDAQ STOCKHOLM", "USD") is False
    assert bare_ticker_spot_allowed("GENX", "NASDAQ", "EUR") is False
    assert spot_symbol_matches("BRK-B", "BRK.B") is True
    assert spot_symbol_matches("OTRO", "GENX") is False
    assert spot_symbol_matches(None, "GENX") is True


def test_spot_writer_rejects_non_us_twin(db):
    # Listado europeo con cierre oficial 25: la foto del ADR americano
    # (74) no pisa la fila ni crea otra; la alerta sigue evaluando la
    # serie canonica que muestra la ficha.
    company = Company(
        ticker="GENX.MC", name="Generic EU", exchange="BME", currency="EUR",
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    day = date(2026, 12, 17)
    _price(db, company, day=day, close="25", adj="25")

    class _Fmp:
        async def quote(self, ticker):
            ts = int(datetime(2026, 12, 17, 20, tzinfo=UTC).timestamp())
            return [{"symbol": "GENX", "price": 74, "timestamp": ts,
                     "volume": 10, "currency": "USD"}]

    asyncio.run(
        FinancialIngestionService()._add_spot_price(db, company, _Fmp(), company.ticker)
    )
    db.commit()

    row = db.scalar(select(MarketPrice).where(MarketPrice.company_id == company.id))
    assert row.close == Decimal("25")
    assert row.source == "yfinance"


def test_spot_writer_rejects_other_symbol(db):
    company = _company(db)
    day = date(2026, 12, 17)
    _price(db, company, day=day, close="25", adj="25")

    class _Fmp:
        async def quote(self, ticker):
            ts = int(datetime(2026, 12, 17, 20, tzinfo=UTC).timestamp())
            return [{"symbol": "OTRO", "price": 74, "timestamp": ts,
                     "volume": 10, "currency": "USD"}]

    asyncio.run(
        FinancialIngestionService()._add_spot_price(db, company, _Fmp(), company.ticker)
    )
    db.commit()

    row = db.scalar(select(MarketPrice).where(MarketPrice.company_id == company.id))
    assert row.close == Decimal("25")
