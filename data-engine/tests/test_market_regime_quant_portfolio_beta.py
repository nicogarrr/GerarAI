"""portfolio_beta: betas individuales por posicion, sin beta agregada (SQLite en memoria)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.entities import Base, Company, MarketPrice, Position
from app.services.market_regime_quant import portfolio_beta

AS_OF = date(2026, 9, 25)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with sessionmaker(engine)() as session:
        yield session


def _company(db, ticker):
    company = Company(ticker=ticker, name=ticker, exchange="NYSE",
                      company_type="operating", valuation_model="unassigned")
    db.add(company)
    db.flush()
    return company


def _prices(db, company, growth, days=300, adj=True):
    start = AS_OF - timedelta(days=days)
    for i in range(days + 1):
        value = Decimal(str(round(100 * growth**i, 6)))
        db.add(MarketPrice(company_id=company.id, date=start + timedelta(days=i), close=value,
                           adj_close=value if adj else None))


def test_no_benchmark_or_no_positions_is_sin_datos(db):
    result = portfolio_beta(db, AS_OF)
    assert result["status"] == "sin datos"
    assert result["positions"] == {}
    _company(db, "^GSPC")  # benchmark pero sin posiciones
    db.commit()
    assert portfolio_beta(db, AS_OF)["status"] == "sin datos"


def test_benchmark_without_adjusted_closes_is_sin_datos(db):
    benchmark = _company(db, "^GSPC")
    asset = _company(db, "AAA")
    db.add(Position(company_id=asset.id, quantity=Decimal("5")))
    _prices(db, benchmark, 1.001, adj=False)
    db.commit()
    result = portfolio_beta(db, AS_OF)
    assert result["status"] == "sin datos"
    assert "sin cierres ajustados" in result["reason"]


def test_betas_are_per_position_and_skip_the_benchmark_itself(db):
    benchmark = _company(db, "^GSPC")
    asset = _company(db, "AAA")
    db.add_all([
        Position(company_id=asset.id, quantity=Decimal("5")),
        Position(company_id=benchmark.id, quantity=Decimal("1")),
        Position(company_id=_company(db, "ZERO").id, quantity=Decimal("0")),  # cerrada: no cuenta
    ])
    _prices(db, benchmark, 1.001)
    _prices(db, asset, 1.002)
    db.commit()
    result = portfolio_beta(db, AS_OF)
    assert result["status"] == "disponible"
    assert result["benchmark"] == "^GSPC"
    assert list(result["positions"]) == [str(asset.id)]
    betas = result["positions"][str(asset.id)]
    assert betas["63"]["status"] == "disponible"
    assert betas["252"]["status"] == "disponible"
    assert "no beta agregada" in result["scope"]


def test_position_without_enough_history_keeps_status_sin_datos(db):
    benchmark = _company(db, "^GSPC")
    asset = _company(db, "NEW")
    db.add(Position(company_id=asset.id, quantity=Decimal("1")))
    _prices(db, benchmark, 1.001)
    _prices(db, asset, 1.002, days=10)
    db.commit()
    result = portfolio_beta(db, AS_OF)
    assert result["status"] == "sin datos"
    assert result["positions"][str(asset.id)]["63"]["status"] == "sin datos"
