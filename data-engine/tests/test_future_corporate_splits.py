"""Los splits anunciados pueden guardarse, pero no anticiparse en el libro."""

from datetime import date
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import corporate_actions
from app.core.database import Base, get_db
from app.models import CorporateAction, Position, Transaction
from app.services import corporate_actions_service
from tests.test_dividend_ingestion import _company
from tests.test_split_mixed_legs import _buy

URL = "/api/corporate-actions"
EFFECTIVE = date(2025, 6, 2)


@pytest.fixture
def book(monkeypatch):
    monkeypatch.setattr(corporate_actions_service, "_today", lambda: date(2025, 6, 1))
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, info={"tenant_id": 1})
    with factory() as db:
        _buy(db, _company(db), "10", "100", date(2025, 1, 10))
        db.commit()

    def _db():
        with factory() as db:
            yield db

    app = FastAPI()
    app.include_router(corporate_actions.router, prefix=URL)
    app.dependency_overrides[get_db] = _db
    with TestClient(app) as client:
        yield client, factory
    engine.dispose()


def _assert_book(factory, qty, price):
    with factory() as db:
        leg = db.scalars(select(Transaction).where(Transaction.action == "buy")).one()
        position = db.scalars(select(Position)).one()
        assert leg.quantity == position.quantity == Decimal(qty)
        assert leg.price == position.average_cost == Decimal(price)
        assert position.cost_basis_native == Decimal("1000")


@pytest.mark.parametrize(("kind", "ratio"), [("split", 2), ("reverse_split", 0.5)])
def test_future_split_immediate_creation_rolls_back(book, kind, ratio):
    client, factory = book
    response = client.post(URL, json={
        "ticker": "AAPL", "action_type": kind, "ratio": ratio,
        "effective_date": EFFECTIVE.isoformat(),
    })
    assert response.status_code == 400, response.text
    assert client.get(URL).json() == []
    with factory() as db:
        assert db.scalar(select(CorporateAction)) is None
    _assert_book(factory, "10", "100")


@pytest.mark.parametrize(("kind", "ratio", "qty", "price"), [
    ("split", 2, "20", "50"), ("reverse_split", 0.5, "5", "200"),
])
def test_pending_split_waits_for_effective_date_and_applies_once(book, monkeypatch, kind, ratio, qty, price):
    client, factory = book
    response = client.post(URL, json={
        "ticker": "AAPL", "action_type": kind, "ratio": ratio,
        "effective_date": EFFECTIVE.isoformat(), "apply_now": False,
    })
    assert response.status_code == 201
    apply_url = f"{URL}/{response.json()['id']}/apply"
    early = client.post(apply_url)
    assert early.status_code == 400, early.text
    [pending] = client.get(URL).json()
    assert pending["applied"] is False and pending["applied_at"] is None
    _assert_book(factory, "10", "100")

    monkeypatch.setattr(corporate_actions_service, "_today", lambda: EFFECTIVE)
    for _ in range(2):
        result = client.post(apply_url)
        assert result.status_code == 200 and result.json()["applied"] is True
        _assert_book(factory, qty, price)
