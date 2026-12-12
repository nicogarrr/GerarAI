"""Escenarios DCF con valor por acción <= 0: N/D explicado, nunca cifra negativa.

Caso real (AMZN, 30-oct-2026): margen FCF FY 1,07 %; el escenario bajista
(margen base − 6 pp) quema caja y el modelo publicaba «bear -45,82» como si
fuera una valoración. Convención d2656966 (un múltiplo negativo es N/D): el
escenario sale N/D con el motivo, el bruto queda en la traza y sigue
ponderando el esperado (bear <= base se mantiene).
"""

import pytest

from app.core.database import SessionLocal, init_db
from app.services.valuation_service import ValuationService
from tests.test_valuation_engines_refined import (
    _add_facts,
    _add_price,
    _add_traceable_wacc,
    _cleanup,
    _make_company,
)

# Margen FCF 1,1 %: el bear (margen − 6 pp) queda en −4,9 % y quema caja.
# Deuda neta 100: con la banda de WACC por capitalización (11,5 % para una
# empresa de este tamaño) el base sigue positivo y solo el bear sale N/D.
FACTS = {"revenue": 1000, "free_cash_flow": 11, "revenue_growth": 0.07, "shares_diluted": 100, "net_debt": 100}


def _value(db, ticker, facts=FACTS, tags=(), price=2.7):
    company = _make_company(
        db, ticker, company_type="standard", valuation_model="standard_dcf", factor_tags=list(tags)
    )
    _add_facts(db, company, facts)
    _add_price(db, company, price)
    _add_traceable_wacc(db, company)
    return ValuationService().value_company(db, company)


def test_far_value_vs_market_is_published_with_warning_and_trace():
    """Nico #4483: distance from market is a warning, not a value veto."""
    init_db()
    db = SessionLocal()
    try:
        result = _value(db, "NDG", facts={**FACTS, "free_cash_flow": 70}, price=200.0)
        assert result["status"] == "ok"
        assert result["publishable"] is True
        assert result["expected_value"] is not None and result["expected_value"] > 0
        assert result["margin_of_safety"] is not None
        warning = result["plausibility_warning"]
        assert warning["code"] == "fair_value_far_from_price"
        assert warning["ratio_to_price"] == pytest.approx(result["expected_value"] / 200.0)
        assert warning["ratio_to_price"] < 0.2
        assert warning["band"] == [0.2, 5.0]
        assert result["trace"]["comparable_price"] == 200.0
        assert result["trace"]["plausibility_warning"] == warning
    finally:
        _cleanup(db, ["NDG"])
        db.close()


def test_bear_sin_terminal_positivo_no_inventa_esperado():
    init_db()
    db = SessionLocal()
    try:
        result = _value(db, "NDA")
        assert result["status"] == "partial"
        assert result["publishable"] is False
        assert result["bear_value"] is None
        assert result["base_value"] > 0
        assert result["bull_value"] > result["base_value"]
        assert result["expected_value"] is None
        assert result["margin_of_safety"] is None
        bear = result["trace"]["scenarios"]["bear"]
        assert bear["trace"]["missing_inputs"] == ["positive_terminal_fcf"]
        assert bear["value_per_share_raw"] is None
        assert "FCF terminal no positivo" in result["scenario_notes"]["bear"]
        assert "reponderan" in result["scenario_notes"]["expected"]
        assert result["trace"]["expected_value_raw"] is None
    finally:
        _cleanup(db, ["NDA"])
        db.close()


def test_positive_scenarios_have_no_notes_and_keep_values():
    init_db()
    db = SessionLocal()
    try:
        healthy = {"revenue": 1000, "free_cash_flow": 120, "revenue_growth": 0.07, "shares_diluted": 100, "net_debt": 200}
        result = _value(db, "NDB", facts=healthy, price=20.0)
        assert result["status"] == "ok"
        assert result["scenario_notes"] == {}
        assert result["bear_value"] is not None and result["bear_value"] > 0
        assert result["bear_value"] < result["base_value"] < result["bull_value"]
        assert "value_per_share_raw" not in result["trace"]["scenarios"]["bear"]
    finally:
        _cleanup(db, ["NDB"])
        db.close()


def test_negative_expected_value_is_explained_nd():
    """Deuda muy por encima del EV: hasta el base sale <= 0 y el esperado es N/D."""
    init_db()
    db = SessionLocal()
    try:
        leveraged = {"revenue": 1000, "free_cash_flow": 120, "revenue_growth": 0.07, "shares_diluted": 100, "net_debt": 100000}
        result = _value(db, "NDC", facts=leveraged)
        assert result["status"] == "partial"
        assert result["publishable"] is False
        assert result["trace"]["status"] == "partial"
        assert result["trace"]["publishable"] is False
        assert result["expected_value"] is None
        assert "expected" in result["scenario_notes"]
        assert "N/D" in result["scenario_notes"]["expected"]
        # esperado <= 0 ya era N/D: conserva su propia nota, no la del base negativo
        assert "equity negativo en escenario base" not in result["scenario_notes"]["expected"]
        assert result["trace"]["expected_value_raw"] is not None
        assert result["margin_of_safety"] is None
    finally:
        _cleanup(db, ["NDC"])
        db.close()


def test_negative_expected_with_positive_bull_is_not_publishable():
    """CHTR regression: one positive scenario cannot publish a missing expected."""
    init_db()
    db = SessionLocal()
    try:
        leveraged = {**FACTS, "net_debt": 1000}
        result = _value(db, "NDD", facts=leveraged)
        assert result["bull_value"] is not None and result["bull_value"] > 0
        assert result["expected_value"] is None
        assert result["status"] == result["trace"]["status"] == "partial"
        assert result["publishable"] is result["trace"]["publishable"] is False
        assert "N/D" in result["scenario_notes"]["expected"]
    finally:
        _cleanup(db, ["NDD"])
        db.close()


def _fcf100(nd):
    return {**FACTS, "free_cash_flow": 100, "net_debt": nd}


def test_negative_base_makes_expected_and_margin_nd_even_if_bull_keeps_it_positive():
    """Equity negativo en el base (bull positivo arrastraba el esperado a > 0): N/D con motivo."""
    init_db()
    db = SessionLocal()
    try:
        result = _value(db, "NDE", facts=_fcf100(2100))
        raw_scenarios = result["trace"]["scenarios"]
        assert raw_scenarios["base"]["value_per_share_raw"] < 0
        assert result["bull_value"] > 0
        assert result["trace"]["expected_value_raw"] > 0
        assert result["expected_value"] is None
        assert result["margin_of_safety"] is None
        assert result["status"] == result["trace"]["status"] == "partial"
        assert result["publishable"] is False
        note = result["scenario_notes"]["expected"]
        assert "equity negativo en escenario base" in note
        assert "lo sostendría el escenario alcista" in note
        assert "N/D" in note
    finally:
        _cleanup(db, ["NDE"])
        db.close()


def test_positive_base_with_negative_bear_keeps_the_weighted_expected():
    init_db()
    db = SessionLocal()
    try:
        result = _value(db, "NDF", facts=_fcf100(1000))
        assert result["trace"]["scenarios"]["bear"]["value_per_share_raw"] < 0
        assert result["base_value"] > 0
        assert result["expected_value"] == pytest.approx(result["trace"]["expected_value_raw"])
        assert result["margin_of_safety"] is not None
        assert result["publishable"] is True
        assert "equity negativo en escenario base" not in result["scenario_notes"].get("expected", "")
    finally:
        _cleanup(db, ["NDF"])
        db.close()


def test_small_positive_base_keeps_the_expected():
    """Base 0,38 > 0 (frontera): el esperado se mantiene."""
    init_db()
    db = SessionLocal()
    try:
        result = _value(db, "NDG", facts=_fcf100(2000))
        assert 0 < result["base_value"] < 1
        assert result["expected_value"] is not None and result["publishable"] is True
    finally:
        _cleanup(db, ["NDG"])
        db.close()


def test_terminal_dominante_avisa_en_warnings_visibles():
    """A22: terminal >80 % del EV avisa en warnings[] (lo que la ficha
    muestra), no solo en clamp_notes de la traza. Caso prod CHTR/PRM:
    WACC ~4,7-4,9 % y 87-93 % del valor en el terminal, publicable."""
    init_db()
    db = SessionLocal()
    try:
        company = _make_company(db, "NDT", company_type="standard",
                                valuation_model="standard_dcf", factor_tags=[])
        _add_facts(db, company, {"revenue": 1000, "free_cash_flow": 120,
                                 "revenue_growth": 0.07, "shares_diluted": 100,
                                 "net_debt": 200})
        _add_price(db, company, 20.0)
        _add_traceable_wacc(db, company, value=0.05)
        result = ValuationService().value_company(db, company)
        assert result["trace"]["terminal_value_share"] > 0.80
        warnings = result.get("warnings") or []
        assert [w["code"] for w in warnings] == ["terminal_value_dominates"]
        assert "valor terminal" in warnings[0]["detail"]
        assert "%" in warnings[0]["detail"]
    finally:
        _cleanup(db, ["NDT"])
        db.close()
