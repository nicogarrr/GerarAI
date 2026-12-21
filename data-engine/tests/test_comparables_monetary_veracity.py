"""Offline regression fixtures for monetary comparables and annual ratios."""

from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Company, FinancialFact, Tenant
from app.models.entities import Base
from app.services.metric_calculation_service import MetricCalculationService
from app.services.peer_comparison_service import PeerComparisonService


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            session.add(Tenant(id=1, external_id="monetary-comparables-fixture"))
            session.flush()
            session.info["tenant_id"] = 1
            yield session
    finally:
        engine.dispose()


def _company(db, ticker="FIXTURE"):
    company = Company(
        ticker=ticker,
        name=ticker,
        exchange="TEST",
        currency="EUR",
        company_type="standard",
        valuation_model="standard_dcf",
    )
    db.add(company)
    db.flush()
    return company


def _fact(db, company, metric, value, unit="EUR", year=2025, period=None):
    db.add(
        FinancialFact(
            company_id=company.id,
            metric=metric,
            value=Decimal(value),
            unit=unit,
            period=period or f"{year}-12-31:FY",
            fiscal_year=year,
            fiscal_quarter="FY",
            source_type="test",
            confidence=Decimal("0.95"),
        )
    )


@pytest.mark.parametrize(
    ("income", "income_unit", "sales", "sales_unit", "reason", "expected"),
    [
        ("90", "EUR", "100", "USD", "mixed_currency_inputs", None),
        ("90", "", "100", "EUR", "mixed_currency_inputs", None),
        ("25", "GBP", "10000", "GBp", None, "0.25"),
        ("2500", "GBX", "100", "GBP", None, "0.25"),
        ("25", "EUR", "100", "EUR", None, "0.25"),
        ("0", "EUR", "100", "EUR", None, "0"),
        ("-50", "EUR", "100", "EUR", None, "-0.5"),
        ("90", "EUR", "0", "EUR", "zero_or_invalid_denominator", None),
        ("-90", "EUR", "-100", "EUR", "non_positive_denominator", None),
        ("90", "EUR", None, "EUR", "missing_inputs", None),
    ],
)
def test_same_period_margin_checks_units_and_preserves_zeros(
    db, income, income_unit, sales, sales_unit, reason, expected
):
    company = _company(db)
    _fact(db, company, "net_income", income, income_unit)
    if sales is not None:
        _fact(db, company, "revenue", sales, sales_unit)
    db.flush()

    result = MetricCalculationService().calculate(db, company, "net_margin", persist=False)

    assert result.status == ("unavailable" if expected is None else "ok")
    assert result.value == (None if expected is None else Decimal(expected))
    assert result.calculation_trace.get("reason") == reason
    if income_unit in ("GBP", "GBX"):
        assert result.numerator == Decimal("25") and result.denominator == Decimal("100")
        assert result.calculation_trace["monetary_input_currency"] == "GBP"


@pytest.mark.parametrize(
    ("third_unit", "expected_n", "median"),
    [
        ("USD", 2, None),
        ("EUR", 3, "0.30000000"),
    ],
)
def test_mixed_currency_peer_does_not_unlock_benchmark(db, monkeypatch, third_unit, expected_n, median):
    target, first, second, third, missing = [
        _company(db, symbol) for symbol in ("TGT", "FDA", "FDB", "FDC", "FDD")
    ]
    for company, income, income_unit, sales_unit in (
        (target, "15", "EUR", "EUR"),
        (first, "10", "EUR", "EUR"),
        (second, "30", "USD", "USD"),
        (third, "90", "EUR", third_unit),
    ):
        _fact(db, company, "net_income", income, income_unit)
        _fact(db, company, "revenue", "100", sales_unit)
    db.flush()
    service = PeerComparisonService()
    # No selection/provider dependency: the actual prefetch, metric and benchmark paths run.
    monkeypatch.setattr(service, "_find_peers", lambda *_: ([first, second, third, missing], "synthetic", {}))

    result = service.compare(db, target, metrics=["net_margin"])
    benchmark = result["benchmarks"]["net_margin"]

    assert result["peer_count"] == benchmark["peer_sample_size"] == expected_n
    assert benchmark["peer_median"] == median
    assert benchmark["target_value"] == "0.15000000"
    assert benchmark["insufficient_sample"] is (expected_n == 2)
    if median is None:
        assert benchmark["target_vs_peer_median"] is None
        assert benchmark["peer_average"] is None
        assert result["peers_without_data"] == [third.ticker, missing.ticker]
    else:
        assert benchmark["target_vs_peer_median"] == "-0.15000000"
        assert result["peers_without_data"] == [missing.ticker]


@pytest.mark.parametrize(
    ("middle_period", "middle_unit", "reason"),
    [
        ("2024-06-30:FY", "EUR", "incoherent_periods"),
        ("2024-06-30", "EUR", "incoherent_periods"),
        ("2024-12-31:FY", "USD", "mixed_currency_inputs"),
        ("2024-12-31:FY", "EUR", None),
    ],
)
def test_roe_5y_counts_only_aligned_annual_pairs(db, middle_period, middle_unit, reason):
    company = _company(db)
    # First year in pounds/pence, last year in dollars: annual ratios are comparable
    # across reporting currency changes as long as each pair reconciles on its own.
    _fact(db, company, "net_income", "10", "GBP", 2023)
    _fact(db, company, "total_equity", "10000", "GBp", 2023)
    _fact(db, company, "net_income", "20", "EUR", 2024)
    _fact(db, company, "total_equity", "100", middle_unit, 2024, middle_period)
    _fact(db, company, "net_income", "60", "USD", 2025)
    _fact(db, company, "total_equity", "100", "USD", 2025)
    db.flush()
    service = MetricCalculationService()
    result = service.calculate(db, company, "roe_5y", persist=False)

    if reason:
        assert result.status == "unavailable" and result.value is None
        assert result.calculation_trace["coverage"] == "2/5"
        assert result.calculation_trace["years_with_data"] == [2023, 2025]
        assert result.calculation_trace["skipped_years"] == {"2024": reason}
    else:
        assert result.status == "ok" and result.value == Decimal("0.30")
        assert result.calculation_trace["years"] == [2023, 2024, 2025]


@pytest.mark.parametrize(
    ("prior_currency", "prior_amount", "value", "basis"),
    [
        ("GBp", "5000", "0.13333333", "average_current_and_prior_period"),
        ("USD", "50", "0.1", "current_period"),
    ],
)
def test_roic_does_not_average_capital_in_different_currencies(
    db, prior_currency, prior_amount, value, basis
):
    company = _company(db)
    _fact(db, company, "operating_income", "10", "GBP")
    _fact(db, company, "effective_tax_rate", "0", "decimal")
    for year, currency, equity, cash in (
        (2025, "GBP", "100", "0"),
        (2024, prior_currency, prior_amount, prior_amount),
    ):
        _fact(db, company, "total_debt", prior_amount if year == 2024 else "0", currency, year)
        _fact(db, company, "total_equity", equity, currency, year)
        _fact(db, company, "cash_and_equivalents", cash, currency, year)
    db.flush()

    result = MetricCalculationService().calculate(db, company, "roic", persist=False)

    assert result.status == "ok"
    assert result.value == Decimal(value)
    assert result.calculation_trace["invested_capital_basis"] == basis


@pytest.mark.parametrize(
    ("tax_unit", "tax_value", "expected", "tax_source"),
    [
        ("GBp", "2500", "0.075", "reported_income_statement"),
        ("USD", "25", "0.079", "statutory_fallback"),
    ],
)
def test_roic_tax_pair_has_a_common_monetary_basis(db, tax_unit, tax_value, expected, tax_source):
    company = _company(db)
    for metric, value in (
        ("operating_income", "100"),
        ("total_debt", "0"),
        ("total_equity", "1000"),
        ("cash_and_equivalents", "0"),
        ("income_before_tax", "100"),
    ):
        _fact(db, company, metric, value, "GBP")
    _fact(db, company, "income_tax_expense", tax_value, tax_unit)
    db.flush()

    result = MetricCalculationService().calculate(db, company, "roic", persist=False)

    assert result.status == "ok"
    assert result.value == Decimal(expected)
    assert result.calculation_trace["tax_rate_source"] == tax_source


def test_negative_net_debt_with_positive_ebitda_keeps_multiple_unit(db):
    company = _company(db)
    _fact(db, company, "net_debt", "-20000", "GBp")
    _fact(db, company, "ebitda", "100", "GBP")
    db.flush()

    result = MetricCalculationService().calculate(db, company, "net_debt_to_ebitda", persist=False)

    assert (result.status, result.value, result.unit) == ("ok", Decimal("-2"), "x")
