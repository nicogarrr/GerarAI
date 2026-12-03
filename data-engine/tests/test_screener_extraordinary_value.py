"""Screener: un valor mas alla de lo plausible se marca «extraordinary», no se oculta.

QA 3-dic-2026: AIV margen neto 395,10 % y yield 12m 200,73 % salian como
«cumple» a secas. La marca acompana al valor; la fila sigue cumpliendo.

Run from data-engine/:
    pytest tests/test_screener_extraordinary_value.py -v
"""
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, CalculatedMetric, Company
from app.services.metric_plausibility import PLAUSIBILITY_LIMITS, is_extraordinary
from app.services.screener_service import ScreenerService


@pytest.mark.parametrize("metric", sorted(PLAUSIBILITY_LIMITS))
def test_en_el_umbral_no_marca_y_por_encima_si(metric):
    limit = PLAUSIBILITY_LIMITS[metric]
    assert is_extraordinary(metric, limit) is False
    assert is_extraordinary(metric, limit + Decimal("0.01")) is True
    assert is_extraordinary(metric, -limit - Decimal("0.01")) is True


def test_valores_normales_metrica_desconocida_y_formula_no_marcan():
    assert is_extraordinary("net_margin", Decimal("0.40")) is False
    assert is_extraordinary("dividend_yield_ttm", Decimal("0.06")) is False
    assert is_extraordinary("revenue_growth", Decimal("1.6056")) is False  # ABCL 160,56 %: alto, plausible
    assert is_extraordinary("pe_ratio", Decimal("4000")) is False  # sin umbral definido
    assert is_extraordinary("net_margin / fcf_margin", Decimal("9")) is False  # formula, no metrica
    assert is_extraordinary("net_margin", "no-number") is False


def _company(db, ticker):
    company = Company(
        ticker=ticker, name=ticker, exchange="NASDAQ", currency="USD",
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.flush()
    return company


def _metric(db, company, metric, value):
    db.add(CalculatedMetric(
        company_id=company.id, metric=metric, value=Decimal(str(value)), unit="decimal",
        period="annual", fiscal_year=2025, status="ok", definition_version="v1",
        formula="x", source_fact_ids=[], calculation_trace={}, confidence=Decimal("0.9"),
    ))


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def test_margen_395_marca_extraordinary_y_sigue_cumpliendo(db):
    extremo = _company(db, "AIV")
    _metric(db, extremo, "net_margin", "3.951")
    normal = _company(db, "NORM")
    _metric(db, normal, "net_margin", "0.40")
    db.commit()
    result = ScreenerService().run(db, criteria=[{"left": "net_margin", "operator": ">", "right": "0.1"}])
    rows = {r["ticker"]: r for r in result["results"]}
    assert rows["AIV"]["matched"] is True
    assert rows["AIV"]["criteria"][0]["extraordinary"] is True
    assert rows["NORM"]["matched"] is True
    assert "extraordinary" not in rows["NORM"]["criteria"][0]


def test_formula_compuesta_no_hereda_la_marca(db):
    company = _company(db, "FORM")
    _metric(db, company, "net_margin", "3.951")
    db.commit()
    result = ScreenerService().run(db, criteria=[{"left": "net_margin * 2", "operator": ">", "right": "0.1"}])
    (row,) = [r for r in result["results"] if r["ticker"] == "FORM"]
    assert row["criteria"][0]["passed"] is True
    assert "extraordinary" not in row["criteria"][0]
