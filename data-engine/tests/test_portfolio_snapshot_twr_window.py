"""TWR: ventana de operaciones, divisa nueva y relink con cambio manual de caja.

Una foto manual de caja sin ninguna operacion en la ventana (anterior, hoy] no
es rentabilidad: se bloquea la TWR. Con operaciones en la ventana no se
bloquea. Los limites de la ventana son: excluye el dia de la foto anterior e
incluye el dia de la foto actual.
"""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import (
    Base,
    CashBalance,
    Company,
    PortfolioDailySnapshot,
    Position,
    Transaction,
)
from app.services.portfolio_fx_service import PortfolioFXService
from app.services.portfolio_snapshot_service import PortfolioSnapshotService

D0, D1, D2 = date(2026, 1, 1), date(2026, 1, 2), date(2026, 1, 3)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-twr-window"
        yield session
    engine.dispose()


def _company(db):
    company = Company(ticker="AAPL", name="Apple", exchange="NASDAQ", currency="USD", sector="T",
                      industry="T", company_type="holding", valuation_model="unassigned",
                      special_sources=[], special_risks=[], factor_tags=[])
    db.add(company)
    db.flush()
    return company


def _capture(db, cash, day, balance, source="manual"):
    cash.as_of, cash.balance, cash.source = day, Decimal(balance), source
    db.flush()
    return PortfolioSnapshotService().capture(db, as_of=day)


def _tx(db, day, action="buy"):
    portfolio = PortfolioFXService().ensure_portfolio(db)
    db.add(Transaction(portfolio_id=portfolio.id, company_id=_company(db).id if action == "buy" else None,
                       trade_date=day, action=action, quantity=Decimal("1"), price=Decimal("1"),
                       currency="EUR"))
    db.flush()


@pytest.fixture
def cash(db):
    row = CashBalance(currency="EUR", balance=Decimal("1000"), as_of=D0, source="manual")
    db.add(row)
    db.flush()
    return row


# --- (a) operaciones en la ventana: no bloquea ------------------------------------

def test_manual_cash_jump_with_a_transaction_in_the_window_does_not_block_twr(db, cash):
    _capture(db, cash, D0, "1000")
    _tx(db, D1)  # una compra el mismo dia de la foto: dentro de la ventana
    snap = _capture(db, cash, D1, "2000")
    assert snap.metadata_["manual_cash_change"] is False
    assert snap.daily_return == pytest.approx(Decimal("1"))  # con operacion en la ventana no se marca cambio manual y el salto se publica tal cual (daily_return == 1), sin atribuirlo a una aportacion


def test_manual_cash_jump_without_any_transaction_is_blocked(db, cash):
    _capture(db, cash, D0, "1000")
    snap = _capture(db, cash, D1, "2000")
    assert snap.metadata_["manual_cash_change"] is True
    assert snap.daily_return is None and snap.cumulative_twr is None


# --- (d) limites de la ventana -----------------------------------------------------

def test_transaction_on_the_previous_snapshot_day_is_outside_the_window(db, cash):
    _tx(db, D0)  # trade_date == snapshot anterior: NO cuenta
    _capture(db, cash, D0, "1000")
    snap = _capture(db, cash, D1, "2000")
    assert snap.metadata_["manual_cash_change"] is True


def test_transaction_after_the_snapshot_day_is_outside_the_window(db, cash):
    _capture(db, cash, D0, "1000")
    _tx(db, D2)  # trade_date > snapshot actual: NO cuenta
    snap = _capture(db, cash, D1, "2000")
    assert snap.metadata_["manual_cash_change"] is True


def test_transaction_on_the_snapshot_day_is_inside_the_window(db, cash):
    _capture(db, cash, D0, "1000")
    _tx(db, D1)
    assert _capture(db, cash, D1, "2000").metadata_["manual_cash_change"] is False


# --- (b) divisa nueva sin saldo previo y tolerancia ---------------------------------

def test_new_currency_without_previous_balance_is_a_manual_change(db):
    portfolio = PortfolioFXService().ensure_portfolio(db)
    company = _company(db)
    db.add(Position(portfolio_id=portfolio.id, company_id=company.id, quantity=Decimal("10"),
                    market_price=Decimal("100"), currency="EUR", as_of=D0))
    db.flush()
    PortfolioSnapshotService().capture(db, as_of=D0)  # foto previa SIN filas de caja
    db.add(CashBalance(currency="EUR", balance=Decimal("500"), as_of=D1, source="manual"))
    db.flush()
    snap = PortfolioSnapshotService().capture(db, as_of=D1)
    assert snap.metadata_["manual_cash_change"] is True
    assert snap.daily_return is None


@pytest.mark.parametrize("delta,blocked", [("0", False), ("0.005", False), ("0.006", True), ("-0.006", True)])
def test_cash_change_tolerance_is_half_a_cent(db, cash, delta, blocked):
    _capture(db, cash, D0, "1000")
    snap = _capture(db, cash, D1, str(Decimal("1000") + Decimal(delta)))
    assert snap.metadata_["manual_cash_change"] is blocked


def test_non_manual_cash_change_is_not_flagged(db, cash):
    _capture(db, cash, D0, "1000", source="ibkr")
    assert _capture(db, cash, D1, "2000", source="ibkr").metadata_["manual_cash_change"] is False


# --- (c) relink: un cambio manual de caja no se encadena -----------------------------

def _snap(db, portfolio, day, total, *, twr, meta=None):
    row = PortfolioDailySnapshot(
        portfolio_id=portfolio.id, snapshot_date=day, base_currency=portfolio.base_currency,
        positions_value_base=Decimal("0"), cash_value_base=Decimal(total), total_value_base=Decimal(total),
        pricing_coverage=Decimal("1"), net_external_flow_base=Decimal("0"), cumulative_twr=twr,
        metadata_=meta or {})
    db.add(row)
    return row


@pytest.mark.parametrize("manual,linked", [(False, True), (True, False)])
def test_relink_skips_snapshots_flagged_as_manual_cash_change(db, manual, linked):
    portfolio = PortfolioFXService().ensure_portfolio(db)
    _snap(db, portfolio, D0, "1000", twr=Decimal("0"))
    current = _snap(db, portfolio, D1, "1100", twr=None, meta={
        "flow_window": "after_previous_snapshot_through_as_of", "unvalued_intermediate_flows": 0,
        "ambiguous_external_flows": [], "manual_cash_change": manual})
    db.commit()
    PortfolioSnapshotService()._relink_following(db, portfolio.id, D0)
    db.refresh(current)
    if linked:
        assert current.daily_return == pytest.approx(Decimal("0.1"))
        assert current.cumulative_twr == pytest.approx(Decimal("0.1"))
    else:
        assert current.daily_return is None and current.cumulative_twr is None
    assert current.metadata_["manual_cash_change"] is manual
