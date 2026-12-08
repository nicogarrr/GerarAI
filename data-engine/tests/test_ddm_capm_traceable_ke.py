"""Ke con fuente para DDM/FCFE: CAPM del WACC trazable en vez del default del tag.

Antes un banco o aseguradora sin hecho ``cost_of_equity`` (no se ingiere en ningun
sitio) caia en ``tag_default`` y quedaba con el bloqueador ``cost_of_equity_source``.
Ahora, si el WACC trazable pasa todos sus gates, su Ke CAPM (rf + beta * ERP + CRP,
con fechas y fuentes en el trace) entra como ``capm_traceable``. Sin WACC trazable
valido el default y el bloqueo siguen igual: no se relaja ningun criterio.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.models import CalculatedMetric, Tenant
from app.valuation.engines.base import traceable_cost_of_equity
from app.valuation.engines.ddm_fcfe import (
    DividendDiscountEngine,
    FreeCashFlowToEquityEngine,
)
from tests.test_ddm_fcfe_engine import (  # noqa: F401  (db es fixture)
    FCFE_FACTS,
    FY,
    _company,
    _facts,
    _price,
    db,
)

NO_KE = {k: v for k, v in FCFE_FACTS.items() if k != "cost_of_equity"}
DDM_NO_KE = {
    "dividend_per_share": 1.80,
    "shares_diluted": 100.0,
    "payout_ratio": 0.60,
    "eps": 3.00,
    "dividend_growth": 0.03,
    "roe": 0.12,
    "net_income": 300.0,
}
TRACE = {
    "risk_free_rate": "0.04",
    "beta": "1.2",
    "equity_risk_premium": "0.05",
    "country_risk_premium": "0.0",
    "cost_of_equity": "0.10",
}


def _wacc(db, company, *, value="0.09", trace=None, status="ok", created=None, tenant_id=None):
    row = CalculatedMetric(
        tenant_id=tenant_id,
        company_id=company.id,
        metric="wacc",
        value=Decimal(value),
        unit="decimal",
        period=f"{FY}-12-31:FY",
        fiscal_year=FY,
        status=status,
        definition_version="WACC_STANDARD_V1",
        formula="x",
        calculation_trace=TRACE if trace is None else trace,
    )
    if created is not None:
        row.created_at = created
    db.add(row)
    db.commit()
    return row


def _ddm(db, ticker, facts=DDM_NO_KE):
    company = _company(db, ticker)
    _facts(db, company, facts)
    _price(db, company, 30.0)
    return company


def _value_ddm(db, company):
    return DividendDiscountEngine().value(DividendDiscountEngine().build_context(db, company, 30.0))


def test_ddm_uses_the_capm_ke_of_the_traceable_wacc_and_publishes_its_inputs(db):
    company = _ddm(db, "KEOK")
    _wacc(db, company)
    result = _value_ddm(db, company)
    assumptions = result["trace"]["assumptions"]
    assert assumptions["cost_of_equity"] == pytest.approx(0.10)
    assert assumptions["cost_of_equity_source"] == "capm_traceable"
    inputs = assumptions["cost_of_equity_inputs"]
    assert inputs["beta"] == "1.2" and inputs["risk_free_rate"] == "0.04"
    assert inputs["equity_risk_premium"] == "0.05" and inputs["wacc"] == pytest.approx(0.09)
    assert "cost_of_equity_source" not in result["publication_blockers"]


def test_a_cost_of_equity_fact_still_wins_over_the_capm(db):
    company = _ddm(db, "KEFACT", {**DDM_NO_KE, "cost_of_equity": 0.085})
    _wacc(db, company)
    assumptions = _value_ddm(db, company)["trace"]["assumptions"]
    assert assumptions["cost_of_equity"] == pytest.approx(0.085)
    assert assumptions["cost_of_equity_source"] == "financial_facts"
    assert "cost_of_equity_inputs" not in assumptions


def test_without_a_traceable_wacc_the_default_and_the_blocker_stay(db):
    company = _ddm(db, "KENONE")
    result = _value_ddm(db, company)
    assert result["trace"]["assumptions"]["cost_of_equity_source"] == "tag_default"
    assert "cost_of_equity_source" in result["publication_blockers"]


def test_an_unavailable_wacc_does_not_give_a_ke(db):
    company = _ddm(db, "KEUNAV")
    _wacc(db, company, status="unavailable")
    assert traceable_cost_of_equity(db, company) is None
    assert "cost_of_equity_source" in _value_ddm(db, company)["publication_blockers"]


@pytest.mark.parametrize("bad", ["", "abc", "NaN", "0", "-0.1", "1.0", "1.5", None])
def test_a_bad_ke_in_the_trace_is_treated_as_absent(db, bad):
    company = _ddm(db, f"KEBAD{abs(hash(str(bad))) % 9999}")
    _wacc(db, company, trace={**TRACE, "cost_of_equity": bad})
    assert traceable_cost_of_equity(db, company) is None


def test_a_missing_ke_key_is_absent(db):
    company = _ddm(db, "KEMISS")
    _wacc(db, company, trace={"beta": "1.2"})
    assert traceable_cost_of_equity(db, company) is None


def test_a_stale_interest_wacc_gives_no_ke(db):
    # El mismo guard que traceable_wacc: gasto financiero y deuda a mas de 2 ejercicios.
    company = _ddm(db, "KESTALE")
    stale = {
        **TRACE,
        "cost_of_debt_source": "interest_expense_over_debt",
        "inputs": {
            "interest_expense": {"period": "2020-12-31:FY"},
            "total_debt": {"period": "2025-12-31:FY"},
        },
    }
    _wacc(db, company, trace=stale)
    assert traceable_cost_of_equity(db, company) is None


def test_as_of_ignores_a_wacc_computed_after_the_cutoff(db):
    from datetime import date

    company = _ddm(db, "KEASOF")
    _wacc(db, company, created=datetime.now(UTC) + timedelta(days=2))
    assert traceable_cost_of_equity(db, company, as_of=date.today()) is None
    assert traceable_cost_of_equity(db, company) is not None


def test_ke_is_scoped_to_the_tenant_of_the_session(db):
    t1 = Tenant(external_id="k1", name="k1", metadata_={})
    t2 = Tenant(external_id="k2", name="k2", metadata_={})
    db.add_all([t1, t2])
    db.flush()
    company = _ddm(db, "KETEN")
    _wacc(db, company, trace={**TRACE, "cost_of_equity": "0.07"}, tenant_id=t1.id)
    _wacc(db, company, trace={**TRACE, "cost_of_equity": "0.15"}, tenant_id=t2.id)
    db.info["tenant_id"] = t1.id
    assert traceable_cost_of_equity(db, company)[0] == pytest.approx(0.07)
    db.info["tenant_id"] = t2.id
    assert traceable_cost_of_equity(db, company)[0] == pytest.approx(0.15)


def test_fcfe_uses_the_capm_ke_too(db):
    company = _company(db, "KEFCFE", company_type="insurer", valuation_model="fcfe_equity_value")
    _facts(db, company, NO_KE)
    _price(db, company, 20.0)
    _wacc(db, company)
    engine = FreeCashFlowToEquityEngine()
    result = engine.value(engine.build_context(db, company, 20.0))
    assumptions = result["trace"]["assumptions"]
    assert assumptions["cost_of_equity"] == pytest.approx(0.10)
    assert assumptions["cost_of_equity_source"] == "capm_traceable"
    assert "cost_of_equity_source" not in result["publication_blockers"]


def test_fcfe_without_wacc_keeps_the_blocker(db):
    company = _company(db, "KEFCFE0", company_type="insurer", valuation_model="fcfe_equity_value")
    _facts(db, company, NO_KE)
    _price(db, company, 20.0)
    engine = FreeCashFlowToEquityEngine()
    result = engine.value(engine.build_context(db, company, 20.0))
    assert result["trace"]["assumptions"]["cost_of_equity_source"] == "tag_default"
    assert "cost_of_equity_source" in result["publication_blockers"]


@pytest.mark.parametrize("period", ["", "20x0-12-31", "abc"])
def test_a_malformed_operand_period_gives_no_ke(db, period):
    company = _ddm(db, "KEBADPER")
    trace = {
        **TRACE,
        "cost_of_debt_source": "interest_expense_over_debt",
        "inputs": {
            "interest_expense": {"period": period},
            "total_debt": {"period": "2025-12-31:FY"},
        },
    }
    _wacc(db, company, trace=trace)
    assert traceable_cost_of_equity(db, company) is None


def test_a_two_year_interest_gap_is_still_accepted(db):
    company = _ddm(db, "KEFRESH")
    trace = {
        **TRACE,
        "cost_of_debt_source": "interest_expense_over_debt",
        "inputs": {
            "interest_expense": {"period": "2023-12-31:FY"},
            "total_debt": {"period": "2025-12-31:FY"},
        },
    }
    _wacc(db, company, trace=trace)
    assert traceable_cost_of_equity(db, company) is not None


@pytest.mark.parametrize("value", ["0", "1.5", "-0.1"])
def test_a_wacc_value_out_of_range_gives_no_ke(db, value):
    company = _ddm(db, "KEWVAL")
    _wacc(db, company, value=value)
    assert traceable_cost_of_equity(db, company) is None


def test_the_engine_does_not_use_a_wacc_computed_after_its_as_of(db):
    from datetime import date

    company = _ddm(db, "KEENGASOF")
    _wacc(db, company, created=datetime.now(UTC) + timedelta(days=2))
    engine = DividendDiscountEngine()
    result = engine.value(engine.build_context(db, company, 30.0, as_of=date.today()))
    assumptions = result["trace"]["assumptions"]
    assert assumptions["cost_of_equity_source"] == "tag_default"
    assert "cost_of_equity_inputs" not in assumptions
    assert "cost_of_equity_source" in result["publication_blockers"]
