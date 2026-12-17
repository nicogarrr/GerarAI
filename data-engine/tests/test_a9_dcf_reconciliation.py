"""Reconciliación DCF base vs valor justo (auditorías 9/10/11, H5, 0.7 punto 2).

- DCF base 332,07 USD frente a valor justo 366,88 USD sin que la UI dijera
  cuál manda ni por qué difieren.
- Rango declarado 101,95–366,88 que no casa con el escenario bajista
  165,44 USD: ese rango es el contraste DCF + múltiplos de comparables
  (``_fair_value_range``), no un rango de escenarios.

Cubre el constructor compartido (``build_reconciliation``), su uso en el
motor TIR de la tesis (``run_valuation``) y el etiquetado de extremos +
rango de escenarios en ``_fair_value_range``. Sin BD ni red.
"""

import pytest

from app.valuation.scenario_model import build_reconciliation

PROBS = {"bear": 0.25, "base": 0.50, "bull": 0.25}
VALUES = {"bear": 165.44, "base": 332.07, "bull": 420.10}


def _rec(**overrides):
    args = {
        "engine": "standard_dcf",
        "official_key": "expected_value",
        "values": VALUES,
        "probabilities": PROBS,
        "expected": 366.88,
        "reverse": {
            "required_revenue_growth": 0.237,
            "method": "dcf_inverso_plano",
            "fcf_margin": 0.45,
            "wacc": 0.09,
        },
    }
    args.update(overrides)
    return build_reconciliation(**args)


def test_official_is_the_weighted_value_not_the_base():
    rec = _rec()
    assert rec["official_fair_value"] == pytest.approx(366.88)
    assert rec["official_key"] == "expected_value"
    assert rec["base_value"] == pytest.approx(332.07)
    assert "ponderado por escenarios" in rec["official_rule"]
    assert "solo uno de los tres" in rec["official_rule"]


def test_scenario_range_is_min_max_of_scenarios():
    rec = _rec()
    assert rec["scenario_range"] == pytest.approx([165.44, 420.10])


def test_why_base_differs_names_probabilities_and_gap():
    rec = _rec()
    why = rec["why_base_differs"]
    assert why is not None
    assert "+34.81" in why
    assert "25 %" in why and "50 %" in why
    assert "366.88" in why and "332.07" in why


def test_why_base_differs_without_probabilities_still_names_values():
    # Sin probabilidades utilizables en la traza (las tres a None, como
    # devuelve valuation_service._scenario_probabilities cuando el motor
    # no las dejó en ningún sitio conocido) los valores presentes no son
    # «N/D»: el texto citaba el base y luego decía «base N/D».
    rec = _rec(probabilities={"bear": None, "base": None, "bull": None})
    why = rec["why_base_differs"]
    assert why is not None
    assert "165.44" in why and "332.07" in why and "420.10" in why
    assert "N/D" not in why


def test_reverse_dcf_is_single_growth_with_method():
    rec = _rec()
    assert rec["reverse_dcf"]["required_revenue_growth"] == pytest.approx(0.237)  # noqa: E501
    assert rec["reverse_dcf"]["method"] == "dcf_inverso_plano"
    assert rec["reverse_dcf"]["wacc"] == pytest.approx(0.09)


def test_expected_nd_keeps_official_nd_and_range_from_present():
    rec = _rec(
        expected=None,
        expected_note="Valor esperado N/D: equity negativo en escenario base.",
    )
    assert rec["official_fair_value"] is None
    assert rec["expected_note"].startswith("Valor esperado N/D")
    assert rec["scenario_range"] == pytest.approx([165.44, 420.10])
    assert rec["why_base_differs"] is None


def test_missing_scenario_does_not_enter_range_and_is_not_zero():
    rec = _rec(values={"bear": None, "base": 332.07, "bull": 420.10})
    assert rec["bear_value"] is None
    assert rec["scenario_range"] == pytest.approx([332.07, 420.10])
    assert 0.0 not in rec["scenario_range"]


def test_single_present_scenario_has_no_range():
    rec = _rec(values={"bear": None, "base": 332.07, "bull": None})
    assert rec["scenario_range"] is None


def test_expected_equal_to_base_says_so():
    rec = _rec(expected=332.07)
    assert "coincide con el escenario base" in rec["why_base_differs"]


def test_run_valuation_carries_the_same_reconciliation():
    from app.services.shareholder_irr_service import run_valuation
    from app.valuation import shareholder_irr as engine
    from app.valuation import shareholder_irr_rules as rules

    sp = engine.StartingPoint(
        price=100.0,
        shares_diluted=10.0,
        revenue=500.0,
        ebitda=100.0,
        net_income=50.0,
        cash=0.0,
        debt=0.0,
        currency="USD",
        basis="ev_ebitda",
    )
    hist = rules.History(
        years=[2023, 2024, 2025],
        revenue=[400.0, 450.0, 500.0],
        earnings=[80.0, 90.0, 100.0],
        operating_cash_flow=[None, None, None],
        capex=[None, None, None],
    )
    out = run_valuation(sp, hist, discount_rate=0.09)
    rec = out["reconciliation"]
    assert rec["engine"] == "shareholder_irr"
    assert rec["official_key"] == "weighted_value_per_share"
    assert rec["official_fair_value"] == pytest.approx(out["weighted_value_per_share"])
    assert rec["base_value"] == pytest.approx(out["value_per_share"]["base"])
    assert rec["scenario_range"][0] == pytest.approx(out["value_per_share"]["bear"])
    assert rec["scenario_range"][1] == pytest.approx(out["value_per_share"]["bull"])


def test_fair_value_range_names_its_methods_and_carries_scenario_range():
    from app.services.valuation_service import _fair_value_range, _multiple_screens

    screens = _multiple_screens(
        {
            "pe": {"status": "ok", "implied_value_per_share": {"p25": 90.0, "median": 101.95, "p75": 150.0},
                   "peer_stats": {"median": 25.0, "peer_set_size": 8}},
            "ev_to_sales": {"status": "ok", "implied_value_per_share": {"p25": 200.0, "median": 250.0, "p75": 300.0},
                            "peer_stats": {"median": 10.0, "peer_set_size": 6}},
        },
        1.0,
    )
    result = {
        "expected_value": 366.88,
        "bear_value": 165.44,
        "base_value": 332.07,
        "bull_value": 420.10,
        "trace": {},
    }
    fair_range = _fair_value_range(result, {"screens": screens, "value_currency": "USD", "scale_factor_to_listing": 1.0})
    # El rango de contraste NO es el de escenarios: el mínimo sale del PER
    # de comparables (101,95), no del bajista (165,44).
    assert fair_range["low"] == pytest.approx(101.95)
    assert fair_range["high"] == pytest.approx(366.88)
    assert fair_range["kind"] == "cross_method_contrast"
    assert "PER" in fair_range["low_method"]
    assert "DCF" in fair_range["high_method"]
    assert fair_range["scenario_range"] == {"low": 165.44, "high": 420.10}


def test_fair_value_range_without_scenarios_has_no_scenario_range():
    from app.services.valuation_service import _fair_value_range, _multiple_screens

    screens = _multiple_screens(
        {"pe": {"status": "ok", "implied_value_per_share": {"p25": 90.0, "median": 101.95, "p75": 150.0},
                "peer_stats": {"median": 25.0, "peer_set_size": 8}}},
        1.0,
    )
    fair_range = _fair_value_range(
        {"expected_value": 366.88, "trace": {}},
        {"screens": screens, "value_currency": "USD", "scale_factor_to_listing": 1.0},
    )
    assert fair_range["scenario_range"] is None
    assert fair_range["kind"] == "cross_method_contrast"


def test_canonical_display_uses_only_service_verified_units_after_fx():
    from types import SimpleNamespace

    from app.schemas import ValuationResponse
    from app.services.valuation_service import _attach_reconciliation_display
    from app.valuation.currency import scale_per_share_outputs

    company = SimpleNamespace(ticker="MOCK", factor_tags=["adr:8"])
    result = {"ticker": "MOCK", "model_type": "dcf", "status": "ok", "publishable": True,
              "value_currency": "USD", "value_per_share_basis": "ordinary_share", "adr_ratio": 8,
              "bear_value": 60, "base_value": 100, "bull_value": 160, "expected_value": 110,
              "listed_share_values": {"bear": 480, "base": 800, "bull": 1280, "expected": 880},
              "trace": {"reconciliation": _rec(expected=110)}}
    scale_per_share_outputs(result, 0.125)
    _attach_reconciliation_display(result, company)
    wire = ValuationResponse.model_validate(result).model_dump()
    assert wire["trace"]["reconciliation"]["official_fair_value"] == 110  # audit-only, not FX-scaled
    assert wire["trace"]["reconciliation"]["display"] == {
        "official_fair_value": 110, "base_value": 100, "scenario_range": [60, 160],
        "difference_from_base": 10, "weighted_scenarios": None,
        "currency": "USD", "share_basis": "adr",
        "scenarios": {"bear": 60, "base": 100, "bull": 160},
    }
    assert wire["expected_value"] == 13.75
    assert wire["listed_share_values"]["expected"] == 110


@pytest.mark.parametrize("patch", [
    {"status": "partial"}, {"publishable": False}, {"publishable": None},
    {"publication_blockers": ["traceable_wacc"]}, {"expected_value": None},
    {"value_currency": None}, {"value_currency": "GBX"}, {"adr_ratio": 8},
    {"value_per_share_basis": None},
])
def test_canonical_display_withholds_unverified_values(patch):
    from types import SimpleNamespace

    from app.services.valuation_service import _attach_reconciliation_display

    company = SimpleNamespace(ticker="MOCK", factor_tags=[])
    result = {"status": "ok", "publishable": True, "value_currency": "USD", "value_per_share_basis": "ordinary_share",
              "expected_value": 110, "trace": {"reconciliation": _rec()}, **patch}
    _attach_reconciliation_display(result, company)
    assert result["trace"]["reconciliation"]["display"] is None


def test_incomplete_scenario_range_is_not_a_complete_range():
    from types import SimpleNamespace

    from app.services.valuation_service import _attach_reconciliation_display

    company = SimpleNamespace(ticker="MOCK", factor_tags=[])
    result = {"status": "ok", "publishable": True, "value_currency": "EUR", "value_per_share_basis": "ordinary_share",
              "bear_value": None, "base_value": 100, "bull_value": 160, "expected_value": 110,
              "trace": {"reconciliation": _rec()}}
    _attach_reconciliation_display(result, company)
    assert result["trace"]["reconciliation"]["display"] == {
        "official_fair_value": 110, "base_value": 100, "scenario_range": None,
        "difference_from_base": 10, "weighted_scenarios": None,
        "currency": "EUR", "share_basis": "ordinary_share",
        "scenarios": {"bear": None, "base": 100, "bull": 160},
    }


@pytest.mark.parametrize("tags, ratio, listed", [
    (["adr"], None, None), (["adr:8"], 8, None),
    (["adr:8"], 7, {"expected": 770}), (["adr:8"], 8, {"expected": None}),
])
def test_adr_never_falls_back_to_ordinary_amount(tags, ratio, listed):
    from types import SimpleNamespace

    from app.services.valuation_service import _attach_reconciliation_display

    company = SimpleNamespace(ticker="MOCK", factor_tags=tags)
    result = {"status": "ok", "publishable": True, "value_currency": "USD", "value_per_share_basis": "ordinary_share",
              "adr_ratio": ratio, "listed_share_values": listed, "expected_value": 110,
              "trace": {"reconciliation": _rec()}}
    _attach_reconciliation_display(result, company)
    assert result["trace"]["reconciliation"]["display"] is None


def test_service_attaches_sourced_dcf_without_mutating_engine_values():
    from app.services.valuation_service import _attach_dcf_engine_reconciliation

    result = {"expected_value": 120, "base_value": 110, "bear_value": 70, "bull_value": 190,
              "trace": {"engine": "standard_dcf", "scenarios": {key: {"definition": {"probability": value}}
                        for key, value in PROBS.items()}}}
    _attach_dcf_engine_reconciliation(result)
    reconciliation = result["trace"]["reconciliation"]
    assert reconciliation["official_fair_value"] == result["expected_value"] == 120
    assert reconciliation["scenario_probabilities"] == PROBS
    assert reconciliation["scenario_range"] == [70, 190]


@pytest.mark.parametrize("weights,expected,breakdown", [
    ({"bear": 0.25, "base": 0.50, "bull": 0.25}, 105, True),
    ({"bear": 0.25, "base": 0.50, "bull": 0.25}, 110, False),
    ({"bear": 0.25, "base": 0.50, "bull": None}, 105, False),
    ({"bear": 0.25, "base": 0.50, "bull": 0.5}, 105, False),
])
def test_detail_uses_same_units_and_only_explains_reconciled_weights(weights, expected, breakdown):
    from types import SimpleNamespace

    from app.services.valuation_service import _attach_reconciliation_display

    company = SimpleNamespace(ticker="MOCK", factor_tags=["adr:8"])
    result = {"status": "ok", "publishable": True, "value_currency": "USD", "value_per_share_basis": "ordinary_share",
              "adr_ratio": 8, "listed_share_values": {"bear": 60, "base": 100, "bull": 160, "expected": expected},
              "trace": {"reconciliation": _rec(probabilities=weights)}}
    _attach_reconciliation_display(result, company)
    display = result["trace"]["reconciliation"]["display"]
    assert display["difference_from_base"] == expected - 100
    assert bool(display["weighted_scenarios"]) == breakdown
    if breakdown:
        assert display["weighted_scenarios"]["bull"] == {"value": 160, "weight": 0.25}


def test_insurer_engine_reconciliation_official_is_expected_not_base():
    """BRK.B: base 268 frente a esperado 238 — la cifra oficial que
    Inicio/ficha sirven es el esperado; Valoración debe reconciliarla
    también en motores sectoriales, no solo en standard_dcf."""
    from types import SimpleNamespace

    from app.services.valuation_service import (
        _attach_engine_reconciliation,
        _attach_reconciliation_display,
        _reconcile_margin_of_safety,
    )

    result = {
        "status": "ok", "publishable": True, "value_currency": "USD",
        "value_per_share_basis": "ordinary_share",
        "current_price": 237.05,
        "bear_value": 150.0, "base_value": 268.0, "bull_value": 320.0,
        "expected_value": 238.0,
        # Margen heredado del escenario base: debe recalcularse contra
        # el oficial y conservarse entero, no truncarse a 0.
        "margin_of_safety": (268.0 - 237.05) / 268.0,
        "trace": {
            "engine": "insurer",
            "probabilities": {"bear": 0.36, "base": 0.40, "bull": 0.24},
        },
    }
    _attach_engine_reconciliation(result)
    _reconcile_margin_of_safety(result)
    _attach_reconciliation_display(
        result, SimpleNamespace(ticker="BRK.B", factor_tags=[])
    )
    reconciliation = result["trace"]["reconciliation"]
    assert reconciliation["engine"] == "insurer"
    assert reconciliation["official_fair_value"] == pytest.approx(238.0)
    assert reconciliation["base_value"] == pytest.approx(268.0)
    assert reconciliation["display"]["official_fair_value"] == pytest.approx(238.0)
    assert reconciliation["display"]["base_value"] == pytest.approx(268.0)
    assert reconciliation["display"]["difference_from_base"] == pytest.approx(-30.0)
    # (238 - 237,05) / 238 = 0,399 %: pequeño, no nulo, nunca 0.
    assert result["margin_of_safety"] == pytest.approx((238.0 - 237.05) / 238.0)
    assert result["margin_of_safety"] != 0


def test_small_nonzero_margin_is_never_truncated_to_zero():
    from app.services.valuation_service import _reconcile_margin_of_safety

    result = {
        "current_price": 99.96, "expected_value": 100.0,
        "margin_of_safety": 0, "trace": {"engine": "insurer"},
    }
    _reconcile_margin_of_safety(result)
    assert result["margin_of_safety"] == pytest.approx(0.0004)
