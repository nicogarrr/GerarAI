"""Veracidad de /corporate-actions: ni historia antigua que tape lo accionable ni splits duplicados."""

import asyncio
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.api.routes.corporate_actions import _payload, list_actions
from app.models.entities import Base, Company, CorporateAction, Position, Transaction
from app.services.split_ingestion_service import SplitIngestionService


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session


def _company(db, ticker):
    row = Company(ticker=ticker, name=ticker, exchange="NYSE", currency="USD", company_type="operating", valuation_model="unassigned")
    db.add(row)
    db.flush()
    return row


def test_list_cap_trims_old_history_not_recent_actions(db):
    old = _company(db, "OLD")
    recent = _company(db, "NEW")
    for i in range(205):  # splits antiguos importados del universo
        db.add(CorporateAction(tenant_id=1, company_id=old.id, action_type="split", effective_date=date(1970, 1, 1) + timedelta(days=i), ratio=Decimal("2"), applied=False, source="yahoo_finance"))
    db.add(CorporateAction(tenant_id=1, company_id=recent.id, action_type="split", effective_date=date.today() - timedelta(days=2), ratio=Decimal("3"), applied=False, source="yahoo_finance"))
    db.commit()
    rows = list_actions(limit=200, db=db)
    assert len(rows) == 200
    assert rows[0]["ticker"] == "NEW"  # el split reciente entra en la lista
    assert rows == sorted(rows, key=lambda r: r["effective_date"], reverse=True)


class _Yahoo:
    def __init__(self, rows):
        self.rows = rows

    async def splits(self, ticker):
        return self.rows


class _FMP:
    def __init__(self, rows):
        self.rows = rows

    async def splits(self, ticker):
        return self.rows


def test_non_terminating_ratio_is_stored_precision_so_dedupe_matches():
    ratio = SplitIngestionService._parse_ratio({"numerator": 5, "denominator": 3})
    assert ratio == ratio.quantize(Decimal("1e-10"))  # cabe en Numeric(24, 10)


def test_same_split_from_yahoo_then_fmp_one_day_apart_is_not_duplicated(db):
    _company(db, "MCD")
    yahoo = [{"date": 1598832000, "numerator": 2, "denominator": 1}]  # 2020-08-31
    asyncio.run(SplitIngestionService(fmp=_FMP([]), yahoo=_Yahoo(yahoo)).sync_company(db, ticker="MCD"))

    class _YahooDown:
        async def splits(self, ticker):
            raise RuntimeError("down")

    fmp = [{"date": "2020-09-01", "numerator": 2, "denominator": 1}]
    result = asyncio.run(SplitIngestionService(fmp=_FMP(fmp), yahoo=_YahooDown()).sync_company(db, ticker="MCD"))
    assert result["inserted"] == 0 and result["existing"] == 1
    assert len(db.scalars(select(CorporateAction)).all()) == 1


def test_applied_foreign_action_is_still_no_position(db):
    """«Solo mi cartera» no puede colar una aplicada de empresa ajena."""
    foreign = _company(db, "AJENA")
    action = CorporateAction(tenant_id=1, company_id=foreign.id, action_type="split", effective_date=date.today(), ratio=Decimal("2"), applied=True, source="yahoo_finance")
    db.add(action)
    db.commit()
    assert _payload(action, "AJENA", has_holding=False)["no_position"] is True
    assert _payload(action, "AJENA", has_holding=True)["no_position"] is False


def test_closed_position_is_not_a_holding(db):
    """Cantidad 0 = posición cerrada: no cuenta como cartera."""
    from app.services.corporate_actions_service import CorporateActionService

    closed = _company(db, "CERRADA")
    open_ = _company(db, "ABIERTA")
    for company, qty in ((closed, "0"), (open_, "10")):
        db.add(Position(company_id=company.id, quantity=Decimal(qty), average_cost=Decimal("100"), market_price=Decimal("100"), market_value=Decimal(qty) * 100, currency="USD", base_currency="USD", cost_basis_native=Decimal(qty) * 100, as_of=date.today()))
    db.commit()
    held = CorporateActionService.companies_with_holding(db, {closed.id, open_.id})
    assert held == {open_.id}


def test_closed_position_with_trades_is_not_in_portfolio(db):
    """Cerrada con operaciones: libro ajustable, pero fuera de «mi cartera»."""
    from app.services.corporate_actions_service import CorporateActionService

    closed = _company(db, "CERRADA")
    open_ = _company(db, "ABIERTA")
    for company, qty in ((closed, "0"), (open_, "10")):
        db.add(Position(company_id=company.id, quantity=Decimal(qty), average_cost=Decimal("100"), market_price=Decimal("100"), market_value=Decimal(qty) * 100, currency="USD", base_currency="USD", cost_basis_native=Decimal(qty) * 100, as_of=date.today()))
        db.add(Transaction(company_id=company.id, trade_date=date(2025, 1, 10), action="buy", quantity=Decimal("10"), price=Decimal("100"), fees=Decimal("0"), currency="USD"))
    db.commit()
    ids = {closed.id, open_.id}
    assert CorporateActionService.companies_in_portfolio(db, ids) == {open_.id}
    # El libro histórico de la cerrada sigue siendo ajustable.
    assert CorporateActionService.companies_with_holding(db, ids) == ids


def test_list_prioritises_portfolio_over_recent_foreign_noise(db):
    """El tope no puede dejar fuera la cartera tras splits ajenos recientes."""
    mine = _company(db, "MIA")
    foreign = _company(db, "AJENA")
    db.add(Position(company_id=mine.id, quantity=Decimal("5"), average_cost=Decimal("100"), market_price=Decimal("100"), market_value=Decimal("500"), currency="USD", base_currency="USD", cost_basis_native=Decimal("500"), as_of=date.today()))
    db.add(CorporateAction(tenant_id=1, company_id=mine.id, action_type="split", effective_date=date(2024, 1, 1), ratio=Decimal("2"), applied=False, source="yahoo_finance"))
    for i in range(5):
        db.add(CorporateAction(tenant_id=1, company_id=foreign.id, action_type="split", effective_date=date.today() - timedelta(days=i), ratio=Decimal("2"), applied=False, source="yahoo_finance"))
    db.commit()
    rows = list_actions(limit=3, db=db)
    tickers = [row["ticker"] for row in rows]
    assert "MIA" in tickers
    mia = next(row for row in rows if row["ticker"] == "MIA")
    assert mia["in_portfolio"] is True
    assert all(row["in_portfolio"] is False for row in rows if row["ticker"] == "AJENA")
    # La lista devuelta va ordenada por fecha, no por prioridad de inclusión.
    assert rows == sorted(rows, key=lambda r: r["effective_date"], reverse=True)
