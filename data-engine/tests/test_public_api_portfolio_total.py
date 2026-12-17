"""The EUR total and position weights cover the account, not the first 200 rows."""
from contextlib import contextmanager
from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes import public_api as routes
from app.core import rate_limit
from app.core.database import Base
from app.models.api_key import ApiKey
from app.models.entities import AuditLog, Company, Position, Tenant, ThesisVersion
from app.schemas.public_v1 import PublicPortfolioResponse
from app.services import public_api as service


@pytest.fixture
def portfolio_client(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine, tables=[
        Tenant.__table__, Company.__table__, ApiKey.__table__, AuditLog.__table__,
        Position.__table__, ThesisVersion.__table__,
    ])
    with Session(engine) as db:
        db.add_all([Tenant(id=1, external_id="owner", name="Owner"), Tenant(id=2, external_id="other", name="Other")])
        db.commit()
        _, key = service.create_key(db, tenant_id=1, user_id="fixture", name="fixture", scopes=["portfolio:read"])
        db.add_all(Company(id=i, ticker=f"T{i:03}", name=f"Holding {i}", exchange="NASDAQ", company_type="operating", valuation_model="dcf") for i in range(1, 204))
        db.commit()
        db.add_all(Position(
            id=i, tenant_id=1, company_id=i, quantity=1, currency="USD",
            market_value_base=1, updated_at=datetime(2026, 11, 1),
        ) for i in range(1, 201))
        db.add(Position(id=202, tenant_id=2, company_id=202, quantity=1, market_value_base=999))
        db.add(Position(id=203, tenant_id=1, company_id=203, quantity=0, market_value_base=999))
        db.commit()

    @contextmanager
    def session_local():
        with Session(engine) as session:
            yield session

    async def record(_bucket, **_kwargs):
        return 1, 12, False

    monkeypatch.setattr(routes, "SessionLocal", session_local)
    monkeypatch.setattr(rate_limit, "record_public_api_hit", record)
    app = FastAPI()
    app.include_router(routes.public_router)
    yield TestClient(app), {"Authorization": f"Bearer {key}"}, session_local
    engine.dispose()


def _request(client, headers):
    response = client.get("/api/v1/portfolio", headers=headers)
    assert response.status_code == 200
    assert response.json()["meta"]["request_id"] == response.headers["x-request-id"]
    PublicPortfolioResponse.model_validate(response.json())
    return response.json()["data"]


@pytest.mark.parametrize("tail_value,expected_total,expected_weight", [(1, 201, 0.50), (-50, 150, 0.40), (None, None, None)])
def test_portfolio_cap_does_not_cap_account_total_or_weights(portfolio_client, tail_value, expected_total, expected_weight):
    client, headers, session_local = portfolio_client
    with session_local() as db:
        db.add(Position(id=201, tenant_id=1, company_id=201, quantity=-1 if tail_value == -50 else 1,
                        currency="USD", market_value_base=tail_value, updated_at=datetime(2026, 11, 2)))
        db.commit()

    data = _request(client, headers)
    assert len(data["posiciones"]) == 200
    assert data.get("valor_total_eur") == expected_total
    assert data["posiciones"][0].get("peso_pct") == expected_weight
    assert [item["ticker"] for item in data["posiciones"]] == [f"T{i:03}" for i in range(1, 201)]
    assert data["posiciones_totales"] == 201 and data["posiciones_truncadas"] is True
    assert data["actualizado_en"] == "2026-11-02T00:00:00"
    if expected_total is None:
        assert "valor_total_eur" not in data
        assert all("peso_pct" not in item for item in data["posiciones"])


def test_portfolio_at_cap_has_no_truncation_notice(portfolio_client):
    client, headers, _ = portfolio_client
    data = _request(client, headers)
    assert (len(data["posiciones"]), data["valor_total_eur"]) == (200, 200)
    assert "posiciones_totales" not in data and "posiciones_truncadas" not in data
