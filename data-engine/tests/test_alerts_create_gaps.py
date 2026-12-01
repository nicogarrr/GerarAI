"""POST /api/alerts (create_alert): ticker inexistente, ficha sin verificar y alta valida."""

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.api.routes import alerts as route
from app.models.entities import AlertRule, Base, Company


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session
    engine.dispose()


def _company(db, ticker, *, name, exchange, company_type):
    company = Company(ticker=ticker, name=name, exchange=exchange, currency="USD", sector="Tech",
                      industry="Tech", company_type=company_type, valuation_model="unassigned",
                      special_sources=[], special_risks=[], factor_tags=[])
    db.add(company)
    db.commit()
    return company


def _payload(ticker):
    return route.ManualAlertCreate(ticker=ticker, alert_type="price_above", operator=">", value=150)


def test_unknown_ticker_is_404_and_creates_no_rule(db):
    with pytest.raises(HTTPException) as exc:
        route.create_alert(_payload("NOEXISTE"), db=db)
    assert exc.value.status_code == 404 and exc.value.detail == "Company not found"
    assert db.scalars(select(AlertRule)).all() == []


def test_unverified_stub_company_is_422_and_creates_no_rule(db):
    _company(db, "ZZZZ", name="ZZZZ", exchange="UNKNOWN", company_type="research_candidate")
    with pytest.raises(HTTPException) as exc:
        route.create_alert(_payload("ZZZZ"), db=db)
    assert exc.value.status_code == 422
    assert db.scalars(select(AlertRule)).all() == []


def test_enriched_company_with_same_name_as_ticker_is_not_a_stub(db):
    # Solo es stub si nombre=ticker Y bolsa desconocida Y research_candidate.
    _company(db, "AAPL", name="AAPL", exchange="NASDAQ", company_type="research_candidate")
    rule = route.create_alert(_payload("AAPL"), db=db)
    assert rule.rule_type == "price_above" and rule.company_id is not None
    assert len(db.scalars(select(AlertRule)).all()) == 1


def test_valid_company_creates_the_rule(db):
    _company(db, "MSFT", name="Microsoft", exchange="NASDAQ", company_type="holding")
    rule = route.create_alert(_payload("MSFT"), db=db)
    assert rule.id is not None and rule.rule_type == "price_above"
    assert 150 in rule.condition.values() or 150.0 in rule.condition.values()


def test_unknown_exchange_same_name_but_not_research_candidate_is_not_a_stub(db):
    _company(db, "HOLD", name="HOLD", exchange="UNKNOWN", company_type="holding")
    assert route.create_alert(_payload("HOLD"), db=db).id is not None
