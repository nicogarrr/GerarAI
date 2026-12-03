"""ROIC con |valor| > 200 % es un artefacto del capital invertido casi nulo."""
from decimal import Decimal

import pytest

from app.core.database import SessionLocal
from app.services.metric_calculation_service import MetricCalculationService
from tests.test_calculated_metrics import add_fact, cleanup_metric_test_artifacts, create_test_company

P = "2025-12-31:FY"


def _roic(total_debt: str, total_equity: str, cash: str, metric: str = "roic"):
    cleanup_metric_test_artifacts()
    db = SessionLocal()
    try:
        company = create_test_company(db)
        facts = {"operating_income": "100", "total_debt": total_debt, "total_equity": total_equity,
                 "cash_and_equivalents": cash, "goodwill": "0", "intangible_assets": "0",
                 "operating_lease_liabilities": "0"}
        for name, value in facts.items():
            add_fact(db, company, name, value, period=P, fiscal_year=2025)
        db.commit()
        return MetricCalculationService().calculate(db, company, metric, persist=False)
    finally:
        db.close()
        cleanup_metric_test_artifacts()


@pytest.mark.parametrize("metric", ["roic", "roic_adjusted"])
def test_capital_invertido_casi_nulo_no_publica_roic(metric):
    # capital invertido = 10 + 5 - 10 = 5; NOPAT ~ 79 -> ROIC ~ 1500 %.
    result = _roic("10", "5", "10", metric)
    assert result.status == "unavailable"
    assert result.value is None
    assert result.calculation_trace["reason"] == "roic_out_of_reliable_range"


def test_roic_normal_sigue_calculando():
    # capital invertido = 300 + 800 - 100 = 1000; ROIC ~ 7,9 %, dentro de rango.
    result = _roic("300", "800", "100")
    assert result.status == "ok"
    assert abs(result.value) < Decimal("2")
