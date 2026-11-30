"""POST /api/portfolio/refresh-quotes: cotizaciones solo de posiciones.

El botón de cartera no debe pagar el barrido del universo completo. Esta
prueba fija dos contratos: sin posiciones responde skipped (no llama al
proveedor) y con posiciones pasa SOLO las empresas con posición abierta al
servicio de refresco.
"""

from __future__ import annotations

import asyncio

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import app.api.routes.portfolio as portfolio_route
from app.models.entities import Base, Company, Position, Tenant


def _db():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    tenant = Tenant(external_id="refresh-quotes-test", name="refresh-quotes")
    db.add(tenant)
    db.commit()
    db.info["tenant_id"] = tenant.id
    return db, engine


def _company(db: Session, ticker: str) -> Company:
    company = Company(
        ticker=ticker, name=ticker, exchange="NASDAQ", currency="USD",
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def test_refresh_quotes_without_positions_skips(monkeypatch):
    db, engine = _db()
    try:
        monkeypatch.setattr(
            portfolio_route, "MarketRefreshService",
            lambda: (_ for _ in ()).throw(AssertionError("no debe llamarse")),
        )
        assert portfolio_route.refresh_portfolio_quotes(db) == {
            "status": "skipped", "reason": "no_positions",
        }
    finally:
        db.close()
        engine.dispose()


def test_refresh_quotes_passes_only_open_position_companies(monkeypatch):
    db, engine = _db()
    try:
        held = _company(db, "AAPL")
        other = _company(db, "MSFT")
        db.add(Position(company_id=held.id, tenant_id=db.info["tenant_id"], quantity=1))
        db.commit()
        seen: list[str] = []

        class FakeService:
            async def refresh(self, db, *, companies):
                seen.extend(company.ticker for company in companies)
                return {"status": "ok", "updated": len(companies)}

        monkeypatch.setattr(portfolio_route, "MarketRefreshService", lambda: FakeService())
        monkeypatch.setattr(
            "app.services.async_bridge.run_from_any_context",
            lambda coro: asyncio.run(coro),
        )

        result = portfolio_route.refresh_portfolio_quotes(db)

        assert result == {"status": "ok", "updated": 1}
        assert seen == ["AAPL"]
        assert other.ticker not in seen
    finally:
        db.close()
        engine.dispose()
