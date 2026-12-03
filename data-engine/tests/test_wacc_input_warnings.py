"""Regla A de veracidad del WACC (3-dic-2026, aprobado por Nico): inputs
sospechosos MARCADOS en el trace, valores intactos.

- Coste implicito de deuda (gasto financiero / deuda) fuera de [0,5 %, 25 %]
  -> marca ``implied_cost_of_debt_outside_plausible_band``. Banda cerrada:
  el limite exacto no marca.
- Tasa fiscal de un informe de mas de 3 ejercicios de antiguedad ->
  marca ``tax_rate_report_older_than_3_years``. Justo 3 no marca.

En todos los casos el WACC se calcula con el valor original (resolution
``kept_value_marked``): la marca informa, no corrige.
"""

from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, FinancialFact
from app.services.metric_calculation_service import MetricCalculationService

DEBT = "94756000000"


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _company(db: Session, ticker: str) -> Company:
    company = Company(
        ticker=ticker, name="Sintética", exchange="TEST", currency="USD",
        sector="Tech", industry="SW", company_type="standard",
        valuation_model="standard_dcf", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _fact(company, metric, value, *, year=2025, source_type="wacc_test", unit="USD"):
    return FinancialFact(
        company_id=company.id, metric=metric, value=Decimal(value), unit=unit,
        period=f"{year}-12-31:FY", fiscal_year=year, fiscal_quarter="FY",
        source_type=source_type, is_reported=True, confidence=Decimal("0.90"),
    )


def _inputs(db, company, *, interest="846000000", tax_year=2025):
    db.add_all([
        _fact(company, "risk_free_rate", "0.0511"),
        _fact(company, "beta", "0.687"),
        _fact(company, "equity_risk_premium", "0.0433"),
        _fact(company, "country_risk_premium", "0"),
        _fact(company, "effective_tax_rate", "0.227", year=tax_year),
        _fact(company, "total_debt", DEBT, source_type="SEC"),
        _fact(company, "market_cap", "15276516352", source_type="yfinance"),
        _fact(company, "interest_expense", interest, source_type="SEC"),
    ])
    db.commit()


def _trace(db, company):
    result = MetricCalculationService().calculate(db, company, "wacc", persist=False)
    assert result.status == "ok"
    return result.calculation_trace


@pytest.mark.parametrize(
    "interest",
    ["846000000", "473780000", "23689000000"],  # 0,89 %; justo 0,5 %; justo 25 %
    ids=["dentro_de_banda", "limite_inferior_exacto", "limite_superior_exacto"],
)
def test_coste_implicito_en_banda_o_en_el_limite_no_marca(db, interest):
    company = _company(db, ticker=f"OK{interest[:4]}")
    _inputs(db, company, interest=interest)
    trace = _trace(db, company)
    assert trace["cost_of_debt_source"] == "interest_expense_over_debt"
    assert trace["input_warnings"] == []


@pytest.mark.parametrize(
    "interest",
    ["200000000", "30000000000"],  # 0,21 %; 31,7 %
    ids=["por_debajo_del_0_5", "por_encima_del_25"],
)
def test_coste_implicito_fuera_de_banda_marca_y_conserva_el_valor(db, interest):
    company = _company(db, ticker=f"WARN{interest[:4]}")
    _inputs(db, company, interest=interest)
    trace = _trace(db, company)
    expected = abs(Decimal(interest)) / Decimal(DEBT)
    # El valor NO cambia: entra en el WACC tal cual.
    assert Decimal(trace["cost_of_debt"]) == expected
    (warning,) = [w for w in trace["input_warnings"] if w["input"] == "cost_of_debt"]
    assert warning["code"] == "implied_cost_of_debt_outside_plausible_band"
    assert warning["resolution"] == "kept_value_marked"
    assert Decimal(warning["value"]) == expected


def test_tasa_fiscal_de_hace_mas_de_tres_ejercicios_marca(db):
    company = _company(db, ticker="TAXOLD")
    _inputs(db, company, tax_year=2021)  # 4 ejercicios frente al ancla 2025
    trace = _trace(db, company)
    assert Decimal(trace["tax_rate"]) == Decimal("0.227")  # valor intacto
    (warning,) = [w for w in trace["input_warnings"] if w["input"] == "tax_rate"]
    assert warning["code"] == "tax_rate_report_older_than_3_years"
    assert warning["resolution"] == "kept_value_marked"


def test_tasa_fiscal_de_justo_tres_ejercicios_no_marca(db):
    company = _company(db, ticker="TAXOK")
    _inputs(db, company, tax_year=2022)  # 3 ejercicios: dentro del maximo
    trace = _trace(db, company)
    assert [w for w in trace["input_warnings"] if w["input"] == "tax_rate"] == []
