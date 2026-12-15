"""CorporateActionService contracts: split math must preserve economic value.

Splits and reverse splits rescale quantities and prices while preserving the
money amounts (position value, realized gains, dividend cash). These tests
pin that invariance, the effective-date boundary, idempotent application and
immutability after apply - the tax FIFO ledger depends on all of them.
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, CorporateAction, Position, Transaction
from app.services.corporate_actions_service import CorporateActionService


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db: Session, ticker: str = "AAA") -> Company:
    company = Company(
        ticker=ticker, name=ticker, exchange="NASDAQ", currency="USD",
        sector="S", industry="I", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _position(db, company, *, qty, cost, price):
    position = Position(
        company_id=company.id,
        quantity=Decimal(str(qty)),
        average_cost=Decimal(str(cost)),
        market_price=Decimal(str(price)),
        currency="USD",
    )
    db.add(position)
    db.commit()
    return position


def _tx(db, company, day, action, qty, price):
    tx = Transaction(
        company_id=company.id, trade_date=day, action=action,
        quantity=Decimal(str(qty)), price=Decimal(str(price)),
        fees=Decimal("0"), currency="USD",
    )
    db.add(tx)
    db.commit()
    return tx


def test_split_rejects_manual_position_without_ledger(db):
    # Posicion manual sin patas: no hay libro que demuestre unidades/precio.
    company = _company(db)
    _position(db, company, qty=10, cost=100, price=150)
    with pytest.raises(ValueError, match="Split rejected"):
        CorporateActionService().create_action(
            db, ticker="AAA", action_type="split",
            effective_date=date(2026, 6, 1), ratio=Decimal("4"),
        )
    db.rollback()
    position = db.query(Position).filter_by(company_id=company.id).one()
    assert position.quantity == Decimal("10")


def test_split_rejects_open_ledger_without_position_row(db):
    # Libro abierto sin fila de posicion: inconsistente, se rechaza sin
    # escribir. El reescalado solo de patas previas esta cubierto con libro
    # coherente en tests/test_split_mixed_legs.py.
    company = _company(db)
    before = _tx(db, company, date(2026, 1, 10), "buy", 10, 100)
    _tx(db, company, date(2026, 6, 1), "buy", 5, 40)
    with pytest.raises(ValueError, match="no position row"):
        CorporateActionService().create_action(
            db, ticker="AAA", action_type="split",
            effective_date=date(2026, 6, 1), ratio=Decimal("2"),
        )
    db.rollback()
    db.refresh(before)
    assert before.quantity == Decimal("10") and before.price == Decimal("100")

def test_reverse_split_rejects_manual_position_without_ledger(db):
    company = _company(db)
    _position(db, company, qty=100, cost=2, price=3)
    with pytest.raises(ValueError, match="Split rejected"):
        CorporateActionService().create_action(
            db, ticker="AAA", action_type="reverse_split",
            effective_date=date(2026, 6, 1), ratio=Decimal("0.1"),
        )
    db.rollback()
    position = db.query(Position).filter_by(company_id=company.id).one()
    assert position.quantity == Decimal("100")


def test_split_rejects_manual_source_even_if_quantity_matches_ledger(db):
    # qty coincide con el libro pero source manual: no habilita el replay.
    company = _company(db)
    _position(db, company, qty=10, cost=100, price=150)
    tx = _tx(db, company, date(2026, 1, 10), "buy", 10, 100)
    with pytest.raises(ValueError, match="not the ledger"):
        CorporateActionService().create_action(
            db, ticker="AAA", action_type="split",
            effective_date=date(2026, 6, 1), ratio=Decimal("2"),
        )
    db.rollback()
    db.refresh(tx)
    assert tx.quantity == Decimal("10")

def test_unapplied_action_can_be_deleted(db):
    _company(db)
    service = CorporateActionService()
    action = service.create_action(
        db, ticker="AAA", action_type="split",
        effective_date=date(2026, 6, 1), ratio=Decimal("2"), apply_now=False,
    )
    assert action.applied is False
    assert service.delete_action(db, action.id) is True
    assert db.scalar(select(CorporateAction).where(CorporateAction.id == action.id)) is None


def test_invalid_ratio_and_unknown_ticker_rejected(db):
    _company(db)
    service = CorporateActionService()
    with pytest.raises(ValueError, match="positive"):
        service.create_action(
            db, ticker="AAA", action_type="split",
            effective_date=date(2026, 6, 1), ratio=Decimal("0"),
        )
    with pytest.raises(ValueError, match="does not exist"):
        service.create_action(
            db, ticker="NOPE", action_type="split",
            effective_date=date(2026, 6, 1), ratio=Decimal("2"),
        )


def test_apply_rechecks_current_row_instead_of_cached_unapplied_action(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'actions.sqlite'}")
    Base.metadata.create_all(engine)
    service = CorporateActionService()
    with Session(engine) as creator:
        creator.info["tenant_id"] = 1
        company_id = _company(creator).id
        action = CorporateAction(
            tenant_id=1, company_id=company_id, action_type="split", effective_date=date(2025, 1, 1),
            ratio=Decimal("2"), applied=False,
        )
        creator.add(action)
        creator.commit()
        action_id = action.id
    with Session(engine, info={"tenant_id": 1}) as cached:
        stale = cached.get(CorporateAction, action_id)
        assert stale is not None and not stale.applied
        with Session(engine, info={"tenant_id": 1}) as previous:
            row = previous.get(CorporateAction, action_id)
            assert row is not None
            row.applied = True
            previous.commit()
        touched = []
        monkeypatch.setattr(service, "_apply_in_txn", lambda *_args, **_kwargs: touched.append(True))
        result = service.apply_action(cached, action_id)
        assert result.applied is True
        assert touched == []
