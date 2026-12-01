"""Retiradas IBKR: el signo del importe decide el tipo y el flujo externo.

Un CashTransaction de depositos/retiradas con importe negativo es una RETIRADA.
Si se contara como deposito, el flujo externo del TWR tendria el signo
contrario. Cubre el import (tipo y precio con signo) y el calculo del flujo
neto que alimenta el TWR.
"""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.entities import Base, CashBalance, Transaction
from app.services.ibkr_import_service import IBKRImportService
from app.services.portfolio_fx_service import PortfolioFXService
from app.services.portfolio_snapshot_service import PortfolioSnapshotService

D0, D1 = date(2026, 1, 1), date(2026, 1, 2)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "synthetic-ibkr-withdrawal"
        PortfolioFXService().ensure_portfolio(session)
        yield session
    engine.dispose()


def _xml(type_attr: str, amount: str, tx_id: str = "W1") -> str:
    return (
        "<FlexQueryResponse><FlexStatements><FlexStatement>"
        f'<CashTransactions><CashTransaction type="{type_attr}" amount="{amount}" '
        f'dateTime="2026-01-02" currency="EUR" transactionID="{tx_id}"/></CashTransactions>'
        "</FlexStatement></FlexStatements></FlexQueryResponse>"
    )


def _txs(db):
    return list(db.scalars(select(Transaction).order_by(Transaction.id)).all())


@pytest.mark.parametrize("kind", ["Deposits &amp; Withdrawals", "Withdrawals", "Internal Transfer", "Transfer"])
def test_negative_amount_is_a_withdrawal_with_signed_price(db, kind):
    IBKRImportService().import_flex_xml(db, _xml(kind, "-250.50"), trades_only=False, include_cash_income=True)
    (tx,) = _txs(db)
    assert tx.action == "withdrawal"
    assert tx.price == Decimal("-250.50")


@pytest.mark.parametrize("kind", ["Deposits &amp; Withdrawals", "Deposits", "Transfer"])
def test_positive_and_zero_amount_are_deposits(db, kind):
    IBKRImportService().import_flex_xml(db, _xml(kind, "300", "D1"), trades_only=False, include_cash_income=True)
    IBKRImportService().import_flex_xml(db, _xml(kind, "0", "D0"), trades_only=False, include_cash_income=True)
    assert [(tx.action, tx.price) for tx in _txs(db)] == [("deposit", Decimal("300")), ("deposit", Decimal("0"))]


def test_withdrawal_is_skipped_in_trades_only_import(db):
    res = IBKRImportService().import_flex_xml(db, _xml("Withdrawals", "-250"), trades_only=True, include_cash_income=True)
    assert res["cash_misc_skipped"] == 1 and _txs(db) == []


@pytest.mark.parametrize("price", ["-250", "250"])  # importada (con signo) o manual (positiva)
def test_withdrawal_reduces_net_external_flow_for_twr(db, price):
    portfolio = PortfolioFXService().ensure_portfolio(db)
    cash = CashBalance(currency="EUR", balance=Decimal("1000"), as_of=D0)
    db.add(cash)
    db.flush()
    service = PortfolioSnapshotService()
    service.capture(db, as_of=D0)
    db.add(Transaction(portfolio_id=portfolio.id, trade_date=D1, action="withdrawal",
                       quantity=Decimal("1"), price=Decimal(price), currency="EUR"))
    cash.as_of, cash.balance = D1, Decimal("750")
    db.flush()
    snap = service.capture(db, as_of=D1)
    assert snap.net_external_flow_base == Decimal("-250")
    assert snap.daily_return == pytest.approx(Decimal("0"))  # retirar no es perder


def test_deposit_still_adds_to_net_external_flow(db):
    portfolio = PortfolioFXService().ensure_portfolio(db)
    cash = CashBalance(currency="EUR", balance=Decimal("1000"), as_of=D0)
    db.add(cash)
    db.flush()
    service = PortfolioSnapshotService()
    service.capture(db, as_of=D0)
    db.add(Transaction(portfolio_id=portfolio.id, trade_date=D1, action="deposit",
                       quantity=Decimal("1"), price=Decimal("250"), currency="EUR"))
    cash.as_of, cash.balance = D1, Decimal("1250")
    db.flush()
    snap = service.capture(db, as_of=D1)
    assert snap.net_external_flow_base == Decimal("250")
    assert snap.daily_return == pytest.approx(Decimal("0"))
