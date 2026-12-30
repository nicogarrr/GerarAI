"""Endpoint del comité de 21 agentes: 404, 503 sin cadena y respuesta completa."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes.paper_trading import committee_facts, router
from app.core.database import Base, get_db
from app.llm.free_interactive import FreeLLMUnavailable
from app.models import Tenant
from app.models.paper_trading import PaperTrade
from app.schemas.paper_trading import PaperProposal

NOW = datetime.now(UTC)

app = FastAPI()
app.include_router(router, prefix="/api/paper")


@pytest.fixture
def db():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as session:
        session.add(Tenant(id=1, external_id="paper-1"))
        session.commit()
        session.info["tenant_id"] = 1
        yield session
    engine.dispose()


@pytest.fixture
def client(db):
    app.dependency_overrides[get_db] = lambda: db
    yield TestClient(app)
    app.dependency_overrides.clear()


def _row(db: Session, **kwargs) -> PaperTrade:
    proposal = PaperProposal(
        proposal_key="run-1-EXEL",
        ticker="EXEL",
        direction="long",
        horizon="short",
        thesis="Una tesis simulada con fuente y riesgos",
        conviction="0.8",
        proposed_entry="100",
        stop="96",
        target="110",
        quantity="2",
        inference_basis="Inferido a partir de documentos oficiales",
    )
    row = PaperTrade(**proposal.model_dump(), author="LLM", inference_label="inferencia", status="pending", **kwargs)
    db.add(row)
    db.commit()
    return row


def test_unknown_proposal_is_404(client):
    assert client.post("/api/paper/proposals/999/debate").status_code == 404


def test_missing_free_chain_is_503(client, db, monkeypatch):
    row = _row(db)

    def unavailable():
        raise FreeLLMUnavailable(quota=True)

    monkeypatch.setattr("app.llm.free_interactive.create_free_interactive_provider", unavailable)
    response = client.post(f"/api/paper/proposals/{row.id}/debate")
    assert response.status_code == 503


def test_debate_returns_votes_and_decision(client, db, monkeypatch):
    row = _row(db, mark_price=Decimal("101"), mark_at=NOW - timedelta(hours=2))
    seen = {}

    async def fake_debate(facts, *, provider=None, db=None, timeout_s=90.0):
        seen["facts"] = facts
        return {
            "ticker": facts.ticker,
            "votes": [{"agent": "riesgo", "stance": "favor", "reason": "Stop a 4 %.", "confidence": 0.6, "source": "llm"}],
            "tally": {"favor": 1, "contra": 0, "abstencion": 0, "deciding": 1, "favor_ratio": 1.0},
            "decision": "tomar",
            "decision_reason": "1 a favor frente a 0 en contra.",
            "acta": "El comité decide tomar la operación.",
            "llm_calls": 4,
            "degraded": False,
            "agents": 20,
            "model": "test-model",
        }

    monkeypatch.setattr("app.llm.free_interactive.create_free_interactive_provider", lambda: object())
    monkeypatch.setattr("app.services.trade_committee.debate_trade", fake_debate)
    response = client.post(f"/api/paper/proposals/{row.id}/debate")
    assert response.status_code == 200
    payload = response.json()
    assert payload["proposal_id"] == row.id
    assert payload["decision"] == "tomar"
    assert payload["agents"] == 20
    facts = seen["facts"]
    assert facts.ticker == "EXEL"
    assert facts.entry == Decimal("100")
    assert facts.quote == Decimal("101")
    assert 1.9 < facts.quote_age_h < 2.1


def test_facts_leave_unknown_data_as_none(db):
    row = _row(db)
    facts = committee_facts(db, row)
    assert facts.quote is None
    assert facts.quote_age_h is None
    assert facts.thesis_excerpt == ""
    assert facts.portfolio_weight_pct is None


def _company_position(db: Session, *, unrealized: str = "1000") -> None:
    from app.models.entities import Company, Position

    company = Company(ticker="EXEL", name="Exelixis", exchange="NASDAQ", company_type="stock", valuation_model="dcf")
    db.add(company)
    db.commit()
    db.add(Position(
        tenant_id=1, company_id=company.id, quantity=10, average_cost=80, market_price=100,
        market_value=1000, currency="USD", base_currency="EUR",
        market_value_base=900, cost_basis_base=700, unrealized_pnl_base=Decimal(unrealized),
    ))
    db.commit()


def test_facts_fill_weight_and_tax_from_the_portfolio(db, monkeypatch):
    _company_position(db)
    monkeypatch.setattr("app.services.position_value.gross_weight_pct", lambda own, values: 7.5)
    row = _row(db)
    facts = committee_facts(db, row)
    assert facts.portfolio_weight_pct == 7.5
    assert facts.tax_pct is not None and facts.tax_pct > 0


def test_facts_survive_a_broken_portfolio_engine(db, monkeypatch):
    _company_position(db)

    def boom(*args, **kwargs):
        raise RuntimeError("motor caido")

    monkeypatch.setattr("app.services.position_value.position_base_value", boom)
    row = _row(db)
    facts = committee_facts(db, row)
    assert facts.portfolio_weight_pct is None


def test_debate_over_the_budget_is_503(client, db, monkeypatch):
    """Un debate que se pasa del plazo total responde 503, no deja al cliente colgado."""
    import asyncio

    row = _row(db)

    async def slow_debate(facts, *, provider=None, db=None, timeout_s=90.0):
        await asyncio.sleep(1)
        raise AssertionError("el plazo deberia haber cortado antes")

    monkeypatch.setattr("app.llm.free_interactive.create_free_interactive_provider", lambda: object())
    monkeypatch.setattr("app.services.trade_committee.debate_trade", slow_debate)
    monkeypatch.setattr("app.api.routes.paper_trading.DEBATE_BUDGET_S", 0.01)
    response = client.post(f"/api/paper/proposals/{row.id}/debate")
    assert response.status_code == 503
