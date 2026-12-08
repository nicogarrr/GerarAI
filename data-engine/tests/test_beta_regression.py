"""Beta por regresion propia vs SPY: solo con datos honestos, etiquetada, sin relleno."""

from __future__ import annotations

import asyncio
import math
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models import BenchmarkPrice, Company, Document, FinancialFact, MarketPrice
from app.models.entities import Base
from app.services import wacc_input_service
from app.services.beta_regression import (
    _LOOKBACK_DAYS,
    BETA_REGRESSION_SOURCE_TYPE,
    regression_beta,
)
from app.services.wacc_input_service import WaccInputService
from tests.test_wacc_input_service import _patch_fred, _StubFred


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db, ticker="BETA", **kw):
    values = dict(
        ticker=ticker,
        name=ticker,
        exchange="NASDAQ",
        currency="USD",
        domicile_country="US",
        sector="Tech",
        industry="Tech",
        company_type="operating",
        valuation_model="unassigned",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    values.update(kw)
    company = Company(**values)
    db.add(company)
    db.commit()
    return company


def _weekdays(end: date, n: int) -> list[date]:
    days: list[date] = []
    day = end
    while len(days) < n:
        if day.weekday() < 5:
            days.append(day)
        day -= timedelta(days=1)
    return sorted(days)


def _series(days, factor):
    market, asset = [100.0], [100.0]
    for i in range(1, len(days)):
        r = 0.01 * math.sin(i * 1.7) + 0.004 * math.cos(i * 0.37)
        market.append(market[-1] * (1 + r))
        asset.append(asset[-1] * (1 + factor * r))
    return market, asset


def _load(db, company, end, n=300, factor=1.5, symbol="SPY", asset_adj=True):
    days = _weekdays(end, n)
    market, asset = _series(days, factor)
    for d, m, a in zip(days, market, asset, strict=True):
        db.add(BenchmarkPrice(symbol=symbol, date=d, close=m, adj_close=m, source="yfinance"))
        db.add(
            MarketPrice(
                company_id=company.id,
                date=d,
                close=a,
                adj_close=a if asset_adj else None,
                source="yfinance",
            )
        )
    db.commit()
    return days


END = date(2026, 12, 4)  # viernes
AS_OF = date(2026, 12, 7)


def test_beta_is_the_regression_with_its_provenance(db):
    company = _company(db)
    days = _load(db, company, END)
    out = regression_beta(db, company, AS_OF)
    assert out is not None
    assert out["beta"] == pytest.approx(Decimal("1.5"), abs=Decimal("0.001"))
    assert out["sessions"] == 252 and out["benchmark"] == "SPY"
    assert out["to"] == days[-1].isoformat()
    assert date.fromisoformat(out["from"]) < date.fromisoformat(out["to"])


def test_isin_prefix_us_counts_as_us(db):
    company = _company(db, domicile_country=None, isin="US0378331005")
    _load(db, company, END)
    assert regression_beta(db, company, AS_OF) is not None


@pytest.mark.parametrize(
    "kw",
    [
        {"domicile_country": "ES"},
        {"currency": "EUR"},
        {"currency": ""},
        {"domicile_country": None},
        {"domicile_country": None, "isin": "ES0178430E18"},
        {"domicile_country": None, "isin": "1"},
    ],
)
def test_only_us_usd_companies_get_a_regression_beta(db, kw):
    company = _company(db, **kw)
    _load(db, company, END)
    assert regression_beta(db, company, AS_OF) is None


def test_too_few_sessions_is_absent_not_filled(db):
    company = _company(db)
    _load(db, company, END, n=200)
    assert regression_beta(db, company, AS_OF) is None


def test_exactly_252_returns_needs_253_closes(db):
    company = _company(db)
    _load(db, company, END, n=252)
    assert regression_beta(db, company, AS_OF) is None
    company2 = _company(db, "BETA2")
    _load(db, company2, END, n=253, symbol="SPY2")  # otro simbolo: SPY sigue con 252
    assert regression_beta(db, company2, AS_OF) is None


def test_253_closes_give_exactly_252_returns(db):
    company = _company(db)
    _load(db, company, END, n=253)
    assert regression_beta(db, company, AS_OF)["sessions"] == 252


def test_without_adjusted_closes_there_is_no_beta(db):
    company = _company(db)
    _load(db, company, END, asset_adj=False)
    assert regression_beta(db, company, AS_OF) is None


def test_non_positive_adjusted_closes_are_ignored(db):
    company = _company(db)
    days = _load(db, company, END, n=253)
    row = db.scalar(
        select(MarketPrice).where(MarketPrice.company_id == company.id, MarketPrice.date == days[-1])
    )
    row.adj_close = Decimal("0")
    db.commit()
    assert regression_beta(db, company, AS_OF) is None


def test_a_stale_window_is_absent(db):
    company = _company(db)
    _load(db, company, END)
    assert regression_beta(db, company, END + timedelta(days=7)) is not None
    assert regression_beta(db, company, END + timedelta(days=8)) is None


def test_prices_after_the_cutoff_are_ignored(db):
    company = _company(db)
    _load(db, company, END)
    before = regression_beta(db, company, AS_OF)["beta"]
    for i in range(1, 6):
        d = AS_OF + timedelta(days=i)
        db.add(BenchmarkPrice(symbol="SPY", date=d, close=1, adj_close=1, source="yfinance"))
        db.add(MarketPrice(company_id=company.id, date=d, close=9999, adj_close=9999, source="x"))
    db.commit()
    assert regression_beta(db, company, AS_OF)["beta"] == before


def test_only_the_spy_series_counts(db):
    company = _company(db)
    _load(db, company, END, symbol="QQQ")
    assert regression_beta(db, company, AS_OF) is None


@pytest.mark.parametrize("bad", [None, Decimal("0"), Decimal("-1")])
@pytest.mark.parametrize("table", ["asset", "benchmark"])
def test_a_bad_last_close_in_either_series_breaks_the_252_pairs(db, table, bad):
    # 253 cierres = exactamente 252 retornos; perder cualquiera deja 251: ausente.
    company = _company(db)
    days = _load(db, company, END, n=253)
    model = MarketPrice if table == "asset" else BenchmarkPrice
    where = (
        (MarketPrice.company_id == company.id, MarketPrice.date == days[-1])
        if table == "asset"
        else (BenchmarkPrice.symbol == "SPY", BenchmarkPrice.date == days[-1])
    )
    row = db.scalar(select(model).where(*where))
    row.adj_close = bad
    db.commit()
    assert regression_beta(db, company, AS_OF) is None


def test_the_lookback_covers_252_sessions_with_us_market_holidays(db):
    # 10 festivos NYSE al ano (ausentes en ambas series): 253 cierres abarcan
    # mas dias naturales que 253 dias laborables y deben caber en _LOOKBACK_DAYS.
    company = _company(db)
    weekdays = _weekdays(END, 275)
    holidays = set(weekdays[10::25][:10])
    days = [d for d in weekdays if d not in holidays][-253:]
    assert _LOOKBACK_DAYS - (END - days[0]).days >= 30  # margen para huecos de datos
    market, asset = _series(days, 1.5)
    for d, m, a in zip(days, market, asset, strict=True):
        db.add(BenchmarkPrice(symbol="SPY", date=d, close=m, adj_close=m, source="yfinance"))
        db.add(MarketPrice(company_id=company.id, date=d, close=a, adj_close=a, source="yfinance"))
    db.commit()
    out = regression_beta(db, company, AS_OF)
    assert out is not None and out["sessions"] == 252


# ---- integracion con WaccInputService.refresh ---------------------------------


def _patch(monkeypatch, market):
    async def _market(self, ticker):
        return dict(market)

    async def _no_damodaran(self, as_of):
        return None

    monkeypatch.setattr(WaccInputService, "_yfinance_market_inputs", _market)
    monkeypatch.setattr(WaccInputService, "_damodaran_implied_erp", _no_damodaran)
    _patch_fred(monkeypatch, _StubFred(configured=True))


def _recent_end():
    return _weekdays(date.today() - timedelta(days=1), 1)[-1]


def _beta_facts(db, company):
    return list(
        db.scalars(
            select(FinancialFact).where(
                FinancialFact.company_id == company.id, FinancialFact.metric == "beta"
            )
        )
    )


def test_refresh_stores_a_labelled_regression_beta_when_yahoo_has_none(db, monkeypatch):
    _patch(monkeypatch, {"market_cap": Decimal("1000000")})
    company = _company(db)
    _load(db, company, _recent_end())
    result = asyncio.run(WaccInputService().refresh(db, company))
    (fact,) = _beta_facts(db, company)
    assert fact.source_type == BETA_REGRESSION_SOURCE_TYPE
    assert fact.value == pytest.approx(Decimal("1.5"), abs=Decimal("0.001"))
    assert fact.period == date.today().isoformat()
    assert fact.confidence == Decimal("0.6")
    doc = db.get(Document, fact.source_id)
    assert doc.source_type == BETA_REGRESSION_SOURCE_TYPE
    assert "no es la beta de Yahoo" in doc.metadata_["source"]
    assert doc.metadata_["sessions"] == 252 and doc.metadata_["benchmark"] == "SPY"
    assert doc.metadata_["window_to"] == _recent_end().isoformat()
    assert date.fromisoformat(doc.metadata_["window_from"]) < _recent_end()
    assert doc.id in result["source_document_ids"]
    assert "beta" not in result["missing"]


def test_refresh_keeps_yahoo_beta_and_does_not_regress(db, monkeypatch):
    _patch(monkeypatch, {"beta": Decimal("0.9")})
    company = _company(db)
    _load(db, company, _recent_end())
    asyncio.run(WaccInputService().refresh(db, company))
    (fact,) = _beta_facts(db, company)
    assert fact.source_type == "yfinance" and fact.value == Decimal("0.9")


def test_refresh_without_enough_prices_leaves_beta_missing(db, monkeypatch):
    _patch(monkeypatch, {})
    company = _company(db)
    _load(db, company, _recent_end(), n=100)
    result = asyncio.run(WaccInputService().refresh(db, company))
    assert _beta_facts(db, company) == []
    assert "beta" in result["missing"]


def test_refresh_non_us_company_gets_no_regression_beta(db, monkeypatch):
    _patch(monkeypatch, {})
    company = _company(db, domicile_country="ES", currency="EUR")
    _load(db, company, _recent_end())
    asyncio.run(WaccInputService().refresh(db, company))
    assert _beta_facts(db, company) == []


def test_module_is_wired_in_the_service():
    assert wacc_input_service.WaccInputService._add_regression_beta


@pytest.mark.parametrize("bad", [None, Decimal("0"), Decimal("-1")])
def test_a_bad_middle_close_in_the_asset_drops_the_pair_and_leaves_251(db, bad):
    # El activo pierde la sesion; el benchmark la conserva: ese retorno se omite (no hay
    # retorno de 2 dias), quedan 251 de 252 y no hay beta.
    company = _company(db)
    days = _load(db, company, END, n=254)
    row = db.scalar(
        select(MarketPrice).where(MarketPrice.company_id == company.id, MarketPrice.date == days[100])
    )
    row.adj_close = bad
    db.commit()
    assert regression_beta(db, company, AS_OF) is None


@pytest.mark.parametrize("bad", [None, Decimal("0"), Decimal("-1")])
def test_a_bad_middle_close_in_spy_removes_the_session_and_gives_a_two_day_return(db, bad):
    # SPY pierde la sesion con filtro: desaparece de ambas series y el retorno cubre 2 dias;
    # siguen siendo 252 retornos, asi que hay beta (sin filtro el dato malo rompe o se cuela).
    company = _company(db)
    days = _load(db, company, END, n=254)
    row = db.scalar(
        select(BenchmarkPrice).where(BenchmarkPrice.symbol == "SPY", BenchmarkPrice.date == days[100])
    )
    row.adj_close = bad
    db.commit()
    out = regression_beta(db, company, AS_OF)
    assert out is not None and out["sessions"] == 252
