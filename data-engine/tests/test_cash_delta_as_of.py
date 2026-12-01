"""``_apply_cash_delta``: la fecha de la foto de caja nunca retrocede.

Una venta retroactiva no rebobina ``as_of`` (el saldo es actual); una operacion
POSTERIOR a la foto si la adelanta; con filas duplicadas manda la mas reciente.
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.api.routes import portfolio as route
from app.models.entities import Base, CashBalance

D_OLD = date(2026, 3, 1)
D_SNAP = date(2026, 6, 1)
D_LATE = date(2026, 9, 1)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _row(db, balance, as_of):
    row = CashBalance(
        currency="EUR", balance=Decimal(balance), settled_cash=Decimal(balance),
        interest_rate=Decimal("0"), source="manual", as_of=as_of,
    )
    db.add(row)
    db.flush()
    return row


def _apply(db, delta, as_of):
    return route._apply_cash_delta(
        db, currency="EUR", delta=Decimal(delta), as_of=as_of, source="sale"
    )


def test_without_rows_creates_one_with_the_operation_date(db):
    row = _apply(db, "50", D_OLD)
    assert (row.balance, row.settled_cash, row.as_of, row.source) == (
        Decimal("50"), Decimal("50"), D_OLD, "sale",
    )


def test_retroactive_operation_does_not_rewind_the_snapshot_date(db):
    _row(db, "100", D_SNAP)
    row = _apply(db, "25", D_OLD)
    assert row.as_of == D_SNAP
    assert row.balance == Decimal("125") and row.settled_cash == Decimal("125")


def test_later_operation_advances_the_snapshot_date(db):
    _row(db, "100", D_SNAP)
    row = _apply(db, "-30", D_LATE)
    assert row.as_of == D_LATE
    assert row.balance == Decimal("70")


def test_same_day_operation_keeps_the_date(db):
    _row(db, "100", D_SNAP)
    assert _apply(db, "1", D_SNAP).as_of == D_SNAP


def test_duplicate_rows_use_the_newest_date_and_collapse_to_one(db):
    _row(db, "100", D_OLD)
    _row(db, "200", D_SNAP)
    row = _apply(db, "10", D_OLD)
    db.flush()
    assert row.as_of == D_SNAP  # la mas reciente, no la mas antigua
    assert row.balance == Decimal("310")
    assert len(db.scalars(select(CashBalance)).all()) == 1
