"""Borrado de posiciones en FastAPI con una base SQLite aislada y sin brokers."""

from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes import portfolio as routes
from app.core.database import Base, get_db
from app.models import Company, Portfolio, Position, Tenant, Transaction


@pytest.fixture
def book():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        tenant = Tenant(external_id="qa-delete", name="QA delete")
        other = Tenant(external_id="qa-other", name="QA other")
        company = Company(ticker="QADEL", name="QA instrument", exchange="NASDAQ",
                          company_type="operating", valuation_model="standard_dcf")
        db.add_all([tenant, other, company])
        db.flush()
        ids = tenant.id, other.id, company.id
        db.commit()
    tenant_id, other_id, company_id = ids

    def load(owner, name, *, position=True, trades=True, credited=False):
        with Session(engine) as db:
            db.info.update(tenant_id=owner, user_id=f"qa-{owner}")
            portfolio = Portfolio(name=name, is_default=(name == "A"))
            db.add(portfolio)
            db.flush()
            pf = portfolio.id
            if position:
                db.add(Position(portfolio_id=pf, company_id=company_id, quantity=5, currency="USD",
                                market_price=10, market_value=50, source="ibkr_statement"))
            if trades:
                db.add(Transaction(portfolio_id=pf, company_id=company_id, quantity=7,
                                   price=10, currency="USD", action="buy", trade_date=date(2026, 4, 1)))
            if credited:
                db.add(Transaction(portfolio_id=pf, company_id=company_id, quantity=2, price=10,
                                   currency="USD", action="sell", trade_date=date(2026, 4, 2), credit_cash=True))
            db.commit()
            return pf

    def state(owner):
        with Session(engine) as db:
            db.info.update(tenant_id=owner, user_id=f"qa-{owner}")
            pos = db.execute(select(Position.portfolio_id, Position.quantity).where(Position.company_id == company_id)).all()
            tx = db.execute(select(Transaction.portfolio_id, Transaction.action).where(Transaction.company_id == company_id)).all()
            return sorted(pos), sorted(tx)

    def session_context():
        with Session(engine) as db:
            db.info.update(tenant_id=tenant_id, user_id="qa-delete", username="qa_delete")
            yield db

    app = FastAPI()
    app.include_router(routes.router, prefix="/api/portfolio")
    app.dependency_overrides[get_db] = session_context
    with TestClient(app) as client:
        yield client, tenant_id, other_id, load, state
    engine.dispose()


def remove(client):
    return client.delete("/api/portfolio/holdings/QADEL")


@pytest.mark.parametrize("second_position", [True, False], ids=["two-positions", "other-ledger-only"])
def test_two_portfolios_refuse_before_reversal_or_deletion(book, monkeypatch, second_position):
    client, owner, _, load, state = book
    load(owner, "A", credited=True)
    load(owner, "B", position=second_position, credited=True)
    original = state(owner)
    reversed_sales = []
    monkeypatch.setattr(routes, "_reverse_sale_cash_credit", lambda db, sale, **_: reversed_sales.append(sale.id))
    result = remove(client)
    assert result.status_code == 409
    assert state(owner) == original
    assert reversed_sales == []


def test_snapshot_only_can_be_deleted_and_missing_is_404(book):
    client, owner, _, load, state = book
    load(owner, "B", trades=False)
    assert remove(client).status_code == 204
    assert state(owner) == ([], [])
    assert remove(client).status_code == 404


def test_other_tenant_does_not_make_single_scope_ambiguous(book, monkeypatch):
    client, owner, other, load, state = book
    local_portfolio = load(owner, "A", credited=True)
    load(other, "B", credited=True)
    other_before = state(other)
    reversed_portfolios = []
    monkeypatch.setattr(
        routes, "_reverse_sale_cash_credit", lambda db, sale, **_: reversed_portfolios.append(sale.portfolio_id),
    )
    assert remove(client).status_code == 204
    assert state(owner) == ([], [])
    assert reversed_portfolios == [local_portfolio]
    assert state(other) == other_before
    assert remove(client).status_code == 404
    assert state(other) == other_before
