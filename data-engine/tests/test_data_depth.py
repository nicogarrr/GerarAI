"""Profundidad de datos medida por empresa: n/d con motivo, nada prometido (sin red)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes import companies as companies_route
from app.core.database import get_db
from app.models import Company, FinancialFact, MarketPrice
from app.models.entities import Base, Transcript
from app.services import data_depth_service as svc


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _company(db, ticker="AAA"):
    company = Company(ticker=ticker, name=ticker, exchange="NASDAQ", company_type="operating", valuation_model="dcf")
    db.add(company)
    db.commit()
    return company


def _fact(db, company, year, period, metric="revenue"):
    db.add(FinancialFact(company_id=company.id, metric=metric, value=Decimal(1), period=period, fiscal_year=year))


def test_empty_company_is_nd_with_reason(db):
    company = _company(db)
    out = svc.data_depth(db, company)
    assert out["ticker"] == "AAA"
    assert out["financials"] == {
        "status": "n/d", "fiscal_years": 0, "first_fiscal_year": None, "last_fiscal_year": None,
        "note": "Sin ejercicios anuales guardados para esta empresa.",
    }
    assert out["prices"]["status"] == "n/d" and out["prices"]["days"] == 0
    assert out["prices"]["first_date"] is None and out["prices"]["last_date"] is None
    assert out["transcripts"]["status"] == "n/d" and out["transcripts"]["count"] == 0
    assert "no esta implementada" in out["transcripts"]["note"]


def test_financials_count_only_annual_distinct_years(db):
    company = _company(db)
    _fact(db, company, 1990, "1990-12-31:FY")
    _fact(db, company, 1990, "1990-12-31:FY", metric="net_income")  # mismo año, otra metrica
    _fact(db, company, 2010, "FY")
    _fact(db, company, 2024, "2024-12-31:ANNUAL")
    _fact(db, company, 2025, "2025-03-31:Q1")  # trimestral: no cuenta
    _fact(db, company, None, "2026-12-31:FY")  # sin ejercicio: no cuenta
    db.commit()
    fin = svc.data_depth(db, company)["financials"]
    assert fin["status"] == "ok"
    assert fin["fiscal_years"] == 3
    assert (fin["first_fiscal_year"], fin["last_fiscal_year"]) == (1990, 2024)


def test_only_quarterly_facts_is_nd(db):
    company = _company(db)
    _fact(db, company, 2025, "2025-03-31:Q1")
    db.commit()
    assert svc.data_depth(db, company)["financials"]["status"] == "n/d"


def test_prices_measure_days_and_range_ignoring_zero_close(db):
    company = _company(db)
    other = _company(db, "BBB")
    for d, close in [(date(2006, 1, 2), 5), (date(2026, 12, 4), 9), (date(2010, 5, 5), 0)]:
        db.add(MarketPrice(company_id=company.id, date=d, close=Decimal(close)))
    db.add(MarketPrice(company_id=other.id, date=date(1999, 1, 1), close=Decimal(1)))
    db.commit()
    prices = svc.data_depth(db, company)["prices"]
    assert prices == {
        "status": "ok", "days": 2, "first_date": "2006-01-02", "last_date": "2026-12-04",
        "note": "Sesiones con cierre guardado; no implica serie continua.",
    }


def test_transcripts_count_is_per_company(db):
    company = _company(db)
    other = _company(db, "BBB")
    db.add(Transcript(company_id=company.id, title="Q1", period="2025Q1", transcript_text="x"))
    db.add(Transcript(company_id=other.id, title="Q1", period="2025Q1", transcript_text="x"))
    db.add(Transcript(company_id=other.id, title="Q2", period="2025Q2", transcript_text="x"))
    db.commit()
    mine = svc.data_depth(db, company)["transcripts"]
    assert mine["status"] == "ok" and mine["count"] == 1
    assert "no hay ingesta automatica" in mine["note"]


def test_route_returns_depth_and_404(db):
    _company(db, "ZZZ")
    app = FastAPI()
    app.include_router(companies_route.router, prefix="/companies")
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    ok = client.get("/companies/ZZZ/data-depth")
    assert ok.status_code == 200 and ok.json()["ticker"] == "ZZZ"
    assert ok.json()["prices"]["status"] == "n/d"
    assert client.get("/companies/NOPE/data-depth").status_code == 404


def test_donor_rows_are_used_only_without_own_rows_and_filtered_to_annual(db, monkeypatch):
    from types import SimpleNamespace

    company = _company(db)
    calls = []

    def fake(db_, company_id, **kwargs):
        calls.append(company_id)
        return [
            SimpleNamespace(fiscal_year=2001, period="2001-12-31:FY"),
            SimpleNamespace(fiscal_year=2002, period="2002-03-31:Q1"),  # trimestral: fuera
            SimpleNamespace(fiscal_year=2003, period="2003-12-31:FY"),
        ]

    monkeypatch.setattr(svc, "shared_public_facts", fake)
    fin = svc.data_depth(db, company)["financials"]
    assert calls == [company.id]
    assert (fin["fiscal_years"], fin["first_fiscal_year"], fin["last_fiscal_year"]) == (2, 2001, 2003)
    # Con filas propias el donante ni se consulta.
    calls.clear()
    _fact(db, company, 2024, "2024-12-31:FY")
    db.commit()
    assert svc.data_depth(db, company)["financials"]["fiscal_years"] == 1
    assert calls == []
