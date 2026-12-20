"""Cartera 5/10 (re-test 848cf3ac): coste/P&L, caja, fechas y XIRR.

- Caja del extracto anterior + movimientos ya importados: se reconcilia
  (saldo + efecto del ledger) en vez de excluirse y romper el tramo/XIRR.
- Precio del último cierre (viernes) en foto de fin de semana: se
  arrastra declarado, no marca las posiciones sin valorar.
- Coste derivado del ledger completo (compra posterior al extracto) y
  para posiciones de cualquier fuente sin coste registrado.
"""
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.entities import (
    Base,
    CashBalance,
    CashDailySnapshot,
    Company,
    Position,
    Transaction,
)
from app.services.ibkr_cost_reconciliation import ledger_derived_costs
from app.services.portfolio_cash_reconciliation import reconcile_cash
from app.services.portfolio_snapshot_service import PortfolioSnapshotService

# Viernes -> lunes: 1 día hábil entre ambos.
FRIDAY = date(2026, 12, 18)
MONDAY = date(2026, 12, 21)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db, ticker="ACME"):
    company = Company(
        ticker=ticker, name=ticker, exchange="NASDAQ", currency="EUR",
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _portfolio(db):
    from app.services.portfolio_fx_service import PortfolioFXService

    portfolio = PortfolioFXService().ensure_portfolio(db)
    db.commit()
    return portfolio


def test_cash_reconciled_from_ledger_movements_after_statement(db):
    portfolio = _portfolio(db)
    company = _company(db)
    db.add(Position(
        portfolio_id=portfolio.id, company_id=company.id,
        quantity=Decimal("10"), market_price=Decimal("100"),
        currency="EUR", as_of=MONDAY,
    ))
    db.add(CashBalance(currency="EUR", balance=Decimal("500"), as_of=FRIDAY, source="ibkr_flex"))
    # Compra el lunes ya importada: mueve la caja del viernes.
    db.add(Transaction(
        portfolio_id=portfolio.id, company_id=company.id, trade_date=MONDAY,
        action="buy", quantity=Decimal("1"), price=Decimal("100"),
        fees=Decimal("1"), currency="EUR", external_id="buy-mon",
    ))
    db.commit()

    snapshot = PortfolioSnapshotService().capture(db, as_of=MONDAY)

    # 500 - (100 + 1) = 399 reconciliados; NAV completo, sin hueco.
    assert snapshot.cash_value_base == Decimal("399")
    assert snapshot.total_value_base == Decimal("1399")
    assert snapshot.pricing_coverage == Decimal("1")
    assert snapshot.metadata_["missing_pricing"] == []
    assert snapshot.metadata_["cash_reconciled_from_ledger"] == [
        {"cash_currency": "EUR", "statement_date": FRIDAY.isoformat(), "movements": 1}
    ]
    child = db.scalars(select(CashDailySnapshot)).all()[0]
    assert child.balance_native == Decimal("399")


def test_weekend_snapshot_carries_friday_close_and_cash(db):
    portfolio = _portfolio(db)
    company = _company(db)
    sunday = FRIDAY + timedelta(days=2)
    db.add(Position(
        portfolio_id=portfolio.id, company_id=company.id,
        quantity=Decimal("10"), market_price=Decimal("100"),
        currency="EUR", as_of=FRIDAY,
    ))
    db.add(CashBalance(currency="EUR", balance=Decimal("500"), as_of=FRIDAY, source="ibkr_flex"))
    db.commit()

    snapshot = PortfolioSnapshotService().capture(db, as_of=sunday)

    assert snapshot.total_value_base == Decimal("1500")
    assert snapshot.pricing_coverage == Decimal("1")
    assert snapshot.metadata_["positions_carried_forward"] == [
        {"company_id": company.id, "valuation_date": FRIDAY.isoformat()}
    ]


def test_carried_price_blocked_by_trade_after_price_date(db):
    portfolio = _portfolio(db)
    company = _company(db)
    db.add(Position(
        portfolio_id=portfolio.id, company_id=company.id,
        quantity=Decimal("11"), market_price=Decimal("100"),
        currency="EUR", as_of=FRIDAY,
    ))
    db.add(CashBalance(currency="EUR", balance=Decimal("500"), as_of=MONDAY, source="ibkr_flex"))
    db.add(Transaction(
        portfolio_id=portfolio.id, company_id=company.id, trade_date=MONDAY,
        action="buy", quantity=Decimal("1"), price=Decimal("100"),
        currency="EUR", external_id="buy-after-price",
    ))
    db.commit()

    snapshot = PortfolioSnapshotService().capture(db, as_of=MONDAY)

    # Cantidad actual x precio viejo no es el valor: sin valorar, declarado.
    assert snapshot.metadata_["positions_carried_forward"] == []
    assert snapshot.pricing_coverage < Decimal("1")


def test_ambiguous_cash_movement_blocks_reconciliation(db):
    _portfolio(db)
    db.add(Transaction(
        trade_date=MONDAY, action="cash_misc", quantity=Decimal("1"),
        price=Decimal("100"), currency="EUR", external_id="misc-1",
    ))
    db.commit()
    out = reconcile_cash(
        db, currency="EUR", balance=Decimal("500"),
        statement_as_of=FRIDAY, as_of=MONDAY, known_currencies={"EUR"},
    )
    assert out.balance is None
    assert out.blocker.startswith("ambiguous_cash_movement:")


def test_ledger_derived_cost_for_non_ibkr_position_without_cost(db):
    portfolio = _portfolio(db)
    company = _company(db)
    position = Position(
        portfolio_id=portfolio.id, company_id=company.id,
        quantity=Decimal("15"), average_cost=Decimal("0"),
        market_price=Decimal("130"), currency="EUR", as_of=MONDAY,
        source="manual",
    )
    db.add(position)
    for tid, (action, qty, price) in enumerate(
        [("buy", "10", "100"), ("buy", "10", "120"), ("sell", "5", "150")], start=1
    ):
        db.add(Transaction(
            portfolio_id=portfolio.id, company_id=company.id,
            trade_date=FRIDAY, action=action, quantity=Decimal(qty),
            price=Decimal(price), currency="EUR", external_id=f"t{tid}",
        ))
    db.commit()

    derived = ledger_derived_costs(db, [position])
    assert derived[position.id]["average_cost"] == 110.0
    assert derived[position.id]["basis"] == "trades_ledger"


def test_ledger_derived_cost_refuses_quantity_mismatch(db):
    portfolio = _portfolio(db)
    company = _company(db)
    position = Position(
        portfolio_id=portfolio.id, company_id=company.id,
        quantity=Decimal("15"), average_cost=Decimal("0"),
        market_price=Decimal("130"), currency="EUR", as_of=MONDAY,
        source="manual",
    )
    db.add(position)
    db.add(Transaction(
        portfolio_id=portfolio.id, company_id=company.id, trade_date=FRIDAY,
        action="buy", quantity=Decimal("10"), price=Decimal("100"),
        currency="EUR", external_id="only-10",
    ))
    db.commit()
    assert ledger_derived_costs(db, [position]) == {}
