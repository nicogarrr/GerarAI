"""ROIC con |valor| > 200 % es un artefacto del capital invertido casi nulo."""
from decimal import Decimal

import pytest

from app.core.database import SessionLocal
from app.services.metric_calculation_service import MetricCalculationService
from tests.test_calculated_metrics import add_fact, cleanup_metric_test_artifacts, create_test_company

P = "2025-12-31:FY"


def _roic(total_debt: str, total_equity: str, cash: str, metric: str = "roic", operating_income: str = "100"):
    cleanup_metric_test_artifacts()
    db = SessionLocal()
    try:
        company = create_test_company(db)
        facts = {"operating_income": operating_income, "total_debt": total_debt, "total_equity": total_equity,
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


def _nopat() -> Decimal:
    return Decimal(_roic("0", "1000", "0").calculation_trace["nopat"])


def test_umbral_exacto_200_pct_es_ok_y_por_encima_no():
    nopat = _nopat()
    exact = _roic("0", str(nopat / 2), "0")  # ROIC = 2,00 exacto
    assert exact.status == "ok"
    assert exact.value == Decimal("2.00000000")
    over = _roic("0", str(nopat / Decimal("1.99")), "0")  # ROIC ~ 1,99 sigue ok
    assert over.status == "ok"
    out = _roic("0", str(nopat / Decimal("2.01")), "0")  # ROIC ~ 2,01
    assert out.status == "unavailable"
    assert out.calculation_trace["reason"] == "roic_out_of_reliable_range"


def test_lado_negativo_capital_negativo_y_perdida_grande():
    # Capital invertido negativo (-5) con NOPAT positivo: ROIC ~ -1580 %.
    negative_capital = _roic("0", "5", "10")
    assert negative_capital.status == "unavailable"
    assert negative_capital.value is None
    # Perdida operativa con capital pequeno: |ROIC| > 200 % por el lado negativo.
    loss = _roic("0", "20", "0", operating_income="-100")
    assert loss.status == "unavailable"
    assert loss.calculation_trace["reason"] == "roic_out_of_reliable_range"


def test_perdida_moderada_dentro_de_rango_sigue_publicada():
    result = _roic("0", "1000", "0", operating_income="-100")
    assert result.status == "ok"
    assert -Decimal("2") <= result.value < 0
