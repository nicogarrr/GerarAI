"""Criterio de tesis sobre una metrica de flujo: dato anual, no trimestral.

El 10-Q del Q1 2026 tiene fiscal_year 2026, mas reciente que el 10-K de
2025, y ganaba el orden. «metrica:revenue < 200» comparaba los ingresos de un
trimestre (110) con un umbral anual y disparaba; los ingresos del ultimo año
son 400.
"""
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import AlertRule
from app.models.entities import Base, CalculatedMetric, Company, FinancialFact, ThesisVersion
from app.services.thesis_invalidation_rules import RULE_TYPE, observe


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db: Session) -> Company:
    company = Company(
        ticker="FLOW", name="FLOW", exchange="NASDAQ", currency="USD",
        sector="Tech", industry="Software", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _fact(db, company, metric, value, period, year, quarter):
    db.add(FinancialFact(company_id=company.id, metric=metric, value=Decimal(value), unit="USD",
                         period=period, fiscal_year=year, fiscal_quarter=quarter))
    db.commit()


def _observe(db, company, metric):
    thesis = ThesisVersion(company_id=company.id, version=1, status="final", thesis_markdown="# T",
                           executive_summary="R", rating="watch")
    db.add(thesis)
    db.commit()
    rule = AlertRule(company_id=company.id, name="criterio", rule_type=RULE_TYPE,
                     target={"metric": f"metrica:{metric}", "thesis_version_id": thesis.id})
    return observe(db, rule)


def test_flow_metric_uses_the_last_annual_value_not_a_newer_quarter(db):
    company = _company(db)
    _fact(db, company, "revenue", "400", "2025-12-31:FY", 2025, "FY")
    _fact(db, company, "revenue", "110", "2026-03-31:Q1", 2026, "Q1")
    value, info = _observe(db, company, "revenue")
    assert value == Decimal("400")
    assert info["period"] == "2025-12-31:FY"


def test_quarter_only_flow_metric_is_not_read_as_annual(db):
    company = _company(db)
    _fact(db, company, "net_income", "30", "2026-03-31:Q1", 2026, None)
    value, info = _observe(db, company, "net_income")
    assert value is None
    assert info["status"] == "missing"


def test_balance_metric_still_reads_the_latest_quarter(db):
    company = _company(db)
    _fact(db, company, "cash_and_equivalents", "50", "2025-12-31:FY", 2025, "FY")
    _fact(db, company, "cash_and_equivalents", "70", "2026-03-31:Q1", 2026, "Q1")
    value, _info = _observe(db, company, "cash_and_equivalents")
    assert value == Decimal("70")


@pytest.mark.parametrize("quarter,period", [
    ("Q1", "2026-03-31"),
    (None, "2026-03-31:Q1"),
    (" q1 ", "2026-03-31"),
    (None, "2026-03-31:q1 "),
    (None, "Q1"),
])
def test_newer_quarterly_calculation_cannot_hide_annual_fact(db, quarter, period):
    company = _company(db)
    _fact(db, company, "revenue", "400", "2025-12-31:FY", 2025, "FY")
    db.add(CalculatedMetric(
        company_id=company.id, metric="revenue", value=Decimal("110"), unit="USD", formula="quarter",
        fiscal_year=2026, fiscal_quarter=quarter, period=period,
    ))
    db.commit()

    value, info = _observe(db, company, "revenue")
    assert (value, info["source"], info["period"]) == (Decimal("400"), "financial_fact", "2025-12-31:FY")


def test_calculated_flow_selects_annual_before_limiting(db):
    company = _company(db)
    for year, period, amount in [(2025, "2025-12-31:FY", "400"), (2026, "2026-03-31:Q1", "110")]:
        db.add(CalculatedMetric(
            company_id=company.id, metric="revenue", value=Decimal(amount), unit="USD",
            period=period, fiscal_year=year, formula="revenue",
        ))
    db.commit()
    value, info = _observe(db, company, "revenue")
    assert (value, info["source"], info["period"]) == (Decimal("400"), "calculated_metric", "2025-12-31:FY")


def test_quarterly_calculated_balance_stays_eligible(db):
    company = _company(db)
    db.add(CalculatedMetric(
        company_id=company.id, metric="cash_and_equivalents", value=Decimal("70"),
        unit="USD", period="2026-03-31:Q1", fiscal_year=2026, fiscal_quarter="Q1", formula="balance",
    ))
    db.commit()
    value, info = _observe(db, company, "cash_and_equivalents")
    assert (value, info["period"]) == (Decimal("70"), "2026-03-31:Q1")


def test_future_filing_cannot_override_available_evidence(db):
    company = _company(db)
    today = date.today()
    for year, amount, filed in [(2024, "400", today), (2025, "100", today + timedelta(days=1))]:
        db.add(FinancialFact(
            company_id=company.id, metric="revenue", value=Decimal(amount), unit="USD",
            period=f"{year}-12-31:FY", fiscal_year=year, fiscal_quarter="FY", filed=filed,
        ))
    db.commit()
    value, info = _observe(db, company, "revenue")
    assert value == Decimal("400")
    assert info["filed"] == today.isoformat()


def test_only_future_filing_is_not_an_observation(db):
    company = _company(db)
    db.add(FinancialFact(
        company_id=company.id, metric="cash_and_equivalents", value=Decimal("10"), unit="USD",
        period="2025-12-31:FY", fiscal_year=2025, filed=date.today() + timedelta(days=1),
    ))
    db.commit()
    value, info = _observe(db, company, "cash_and_equivalents")
    assert value is None and info["status"] == "missing"
