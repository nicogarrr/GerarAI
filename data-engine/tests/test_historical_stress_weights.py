"""Pesos del escenario: la exposición incompleta no es un reparto del 100 %."""
from datetime import date
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes.risk import router
from app.core.database import get_db
from app.models import Company, Position
from app.models.entities import Base
from app.services import historical_stress_service as stress
from tests.test_historical_stress import history, series

URL = "/api/risk/historical-stress"


@pytest.fixture
def scenario(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    requests = []

    async def load(symbol):
        requests.append(symbol)
        return history(series() if symbol != "IPO" else {})

    monkeypatch.setattr(stress, "_FAILED_UNTIL", {})
    monkeypatch.setattr(stress, "load_history", load)
    app = FastAPI()
    app.include_router(router, prefix="/api/risk")
    with Session(engine) as db:
        db.info["tenant_id"] = 1
        app.dependency_overrides[get_db] = lambda: db

        def add(ticker, value, *, quantity=1, base="EUR", hold=None, day=13):
            company = db.query(Company).filter_by(ticker=ticker).one_or_none()
            if company is None:
                company = Company(
                    ticker=ticker, name=ticker, exchange="NASDAQ", currency="USD", sector="S",
                    industry="I", company_type="holding", valuation_model="unassigned",
                    special_sources=[], special_risks=[], factor_tags=[],
                )
                db.add(company)
                db.flush()
            db.add(Position(
                company_id=company.id, quantity=Decimal(quantity),
                market_value_base=None if value is None else Decimal(value),
                base_currency=base, currency="USD", as_of=date(2026, 10, day),
                valuation_hold_reason=hold,
            ))
            db.commit()

        with TestClient(app) as client:
            yield client, add, requests
    engine.dispose()


@pytest.mark.parametrize(("extra", "cause"), [
    ({"value": -25, "quantity": -1}, "short_positions"),
    ({"value": None}, "missing_valuations"),
    ({"value": 25, "hold": "pending"}, "missing_valuations"),
    ({"value": 25, "base": "USD"}, "mixed_bases"),
])
def test_bad_denominator_hides_weights_not_individual_history(scenario, extra, cause):
    client, add, requests = scenario
    add("AAA", 75)
    add("BBB", **extra)
    report = client.get(URL).raise_for_status().json()
    assert all(w["status"] == "SIN_DATOS" and "attribution" not in w for w in report["portfolio"])
    assert report["companies"][0]["windows"][1]["status"] == "calculated"
    assert all(c["weight"] is None and c["weight_as_of"] is None for c in report["companies"])
    expected = ["AAA", "BBB"] if cause == "mixed_bases" else ["BBB"]
    assert report["weight_issues"] == {cause: expected}
    if cause == "short_positions":
        assert requests == ["AAA"]
        assert report["companies"][1]["history_failure"] == "short_position"
        assert client.get(URL, params={"ticker": "BBB"}).json()["companies"][0]["windows"][1]["status"] == "calculated"


def test_short_and_unvalued_get_separate_causes_even_if_one_ticker_has_two_sides(scenario):
    client, add, _ = scenario
    add("AAA", 75)
    add("AAA", -10, quantity=-1)
    add("BBB", None)
    report = client.get(URL).raise_for_status().json()
    assert report["weight_issues"] == {"short_positions": ["AAA"], "missing_valuations": ["BBB"]}
    assert report["companies"][0]["weight"] is None
    assert report["companies"][0]["windows"][1]["status"] == "calculated"


def test_missing_history_alone_keeps_known_weights(scenario):
    client, add, _ = scenario
    add("AAA", 75)
    add("IPO", 25, base="eur")
    add("ZERO", 50, quantity=0)
    report = client.get(URL).raise_for_status().json()
    assert not report.get("weight_issues")
    assert [c["weight"] for c in report["companies"]] == [0.75, 0.25]
    assert report["portfolio"][1]["missing_tickers"] == ["IPO"]


def test_two_different_snapshots_for_one_ticker_have_no_single_weight_date(scenario):
    client, add, _ = scenario
    add("AAA", 40, day=12)
    add("AAA", 35, day=13)
    add("BBB", 25)
    report = client.get(URL).raise_for_status().json()
    assert report["portfolio"][1]["status"] == "calculated"
    assert [c["weight"] for c in report["companies"]] == [0.75, 0.25]
    assert [c["weight_as_of"] for c in report["companies"]] == [None, "2026-10-13"]


def test_all_short_is_explained_without_requesting_an_unrelated_quote(scenario):
    client, add, requests = scenario
    add("BBB", -25, quantity=-1)
    report = client.get(URL).raise_for_status().json()
    assert report["weight_issues"] == {"short_positions": ["BBB"]}
    assert report["companies"][0]["history_failure"] == "short_position"
    assert all(w["missing_tickers"] == ["BBB"] for w in report["portfolio"])
    assert requests == []
