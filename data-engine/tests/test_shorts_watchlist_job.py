"""Job de cortos cartera+seguimiento tras flag: sin red en tests."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import Company, Portfolio, Position, Tenant, WatchItem
from app.services import short_positions_service as shorts
from app.services.ticker_ownership_signals import ownership_signals


@pytest.fixture
def db():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        tenant = Tenant(external_id="shorts-job", name="Shorts job")
        session.add(tenant)
        session.flush()
        session.info["tenant_id"] = tenant.id
        yield session
    engine.dispose()


def _company(db, ticker):
    company = Company(ticker=ticker, name=f"{ticker} Co", exchange="BME",
                      currency="EUR", sector="Test", industry="Test",
                      company_type="standard", valuation_model="standard_dcf")
    db.add(company)
    db.flush()
    return company


def _seed(db):
    held = _company(db, "SAN")
    watched = _company(db, "ITX")
    _company(db, "TEF")
    portfolio = Portfolio(name="Principal")
    db.add(portfolio)
    db.flush()
    db.add(Position(portfolio_id=portfolio.id, company_id=held.id, quantity=10,
                    average_cost=5.0, currency="EUR"))
    db.add(WatchItem(symbol="ITX"))
    db.commit()
    return held, watched


def test_flag_apagado_no_refresca(db, monkeypatch):
    monkeypatch.delenv("SHORTS_WATCHLIST_REFRESH_ENABLED", raising=False)
    _seed(db)
    assert shorts.refresh_shorts_for_tracked(db)["status"] == "disabled"
    assert "shorts" not in ownership_signals(db, "SAN")


def test_solo_cartera_y_seguimiento(db, monkeypatch):
    monkeypatch.setenv("SHORTS_WATCHLIST_REFRESH_ENABLED", "true")
    _seed(db)
    seen = []

    async def fake_refresh(db_, company):
        seen.append(company.ticker)
        return {"status": "available"}

    monkeypatch.setattr(shorts, "refresh_shorts", fake_refresh)
    out = shorts.refresh_shorts_for_tracked(db)
    assert out == {"status": "ok", "companies": 2, "statuses": {"available": 2}}
    assert seen == ["ITX", "SAN"]  # TEF no se sigue: no se refresca


def test_una_empresa_rota_no_tumba_el_job(db, monkeypatch):
    monkeypatch.setenv("SHORTS_WATCHLIST_REFRESH_ENABLED", "true")
    _seed(db)

    async def flaky(db_, company):
        if company.ticker == "SAN":
            raise RuntimeError("fuente caida")
        return {"status": "empty"}

    monkeypatch.setattr(shorts, "refresh_shorts", flaky)
    out = shorts.refresh_shorts_for_tracked(db)
    assert out["statuses"] == {"empty": 1, "error": 1}
