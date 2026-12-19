"""Re-test 2cf76501 (6,9): tesis diluidas/margen esperado, DCA 4X sin
margen y objetivo inestable en nombres especulativos.

Tres reglas generales, ningún ticker:

1. La dilución por funding gap reconoce el capital captado: emitir al
   valor es neutro y el objetivo no se mueve solo porque se mueva el
   precio (antes ``value*(1-d)`` trataba la ampliación como dinero
   quemado y el recorte crecía al caer el precio).
2. El margen de seguridad publicado sale del valor esperado publicado
   de la misma tabla; sin esperado no hay margen.
3. El nivel DCA de compra se techa por el margen conocido con los
   umbrales del proveedor de valoración (20/35/50 %): un 4X técnico con
   margen negativo sale 1X declarado, nunca «compra extrema».
"""

from __future__ import annotations

from datetime import date

import pytest

from app.services.dca_signal_engine import (
    VALUATION_MARGIN_THRESHOLDS,
    MonthlyVerdict,
    cap_verdict_by_margin,
    margin_cap_level,
)
from app.services.valuation_level_provider import margin_to_level
from app.valuation.dilution_model import apply_dilution_to_value, run_dilution, DilutionInput
from app.valuation.guardrails import apply_valuation_guardrails


# --- 1. Dilución con crédito -------------------------------------------------


def test_emision_al_valor_es_neutra():
    assert apply_dilution_to_value(10.0, 0.30, issuance_price=10.0) == pytest.approx(10.0)


def test_emision_con_descuento_solo_cuesta_el_descuento():
    # d=30 % emitiendo a 8,5 sobre valor 10: (E+C)/(S+N), no 10*0,7=7.
    assert apply_dilution_to_value(10.0, 0.30, issuance_price=8.5) == pytest.approx(9.55)


def test_coincide_con_run_dilution_pro_forma():
    pro = run_dilution(
        DilutionInput(
            current_shares=100.0,
            new_capital_needed=50.0,
            issuance_price=5.0,
            current_value_per_share=8.0,
        )
    )
    assert apply_dilution_to_value(8.0, pro["dilution_pct"], 5.0) == pytest.approx(
        pro["diluted_value_per_share"]
    )


def test_sin_precio_de_emision_queda_el_recorte_declarado():
    assert apply_dilution_to_value(10.0, 0.30, None) == pytest.approx(7.0)


def test_valor_no_positivo_no_se_diluye_ni_rompe_orden():
    assert apply_dilution_to_value(-2.0, 0.50, 8.5) == -2.0
    assert apply_dilution_to_value(10.0, 0.0, 8.5) == 10.0
    assert apply_dilution_to_value(10.0, float("nan"), 8.5) == 10.0


def test_objetivo_no_cae_solo_porque_caiga_el_precio():
    # Mismo hueco y mismas acciones: al caer el precio de emisión sube d,
    # pero con crédito el valor tiende al precio de emisión, no a cero.
    # Antes: precio 10 -> d=0,26 recorte a 7,4; precio 5 -> d=0,41 a 5,9
    # sobre el mismo valor 10 sin cambio fundamental.
    shares, gap, value = 100.0, 50.0, 10.0
    for price in (10.0, 5.0, 2.0):
        issuance = price * 0.85
        new_shares = gap / issuance
        d = new_shares / (shares + new_shares)
        diluted = apply_dilution_to_value(value, d, issuance)
        assert diluted > value * (1 - min(d, 0.80))
        assert diluted <= value


# --- 2. Margen contra el esperado -------------------------------------------


def _result(**overrides):
    result = {
        "bear_value": 80.0,
        "base_value": 110.0,
        "bull_value": 150.0,
        "expected_value": 100.0,
        "current_price": 125.0,
        "margin_of_safety": 0.40,  # de otra corrida: el esperado da -25 %
        "scenario_probabilities": {"bear": 0.25, "base": 0.5, "bull": 0.25},
        "publication_blockers": [],
        "trace": {"engine": "standard_dcf"},
    }
    result.update(overrides)
    return result


def test_margen_se_recalcula_desde_el_esperado_publicado():
    # Probabilidades que cuadran: 0,25*80+0,5*110+0,25*150 = 112,5; se
    # ajusta el esperado a esa tabla para aislar el margen.
    result = _result(expected_value=112.5)
    apply_valuation_guardrails(result)
    assert result["margin_of_safety"] == pytest.approx((112.5 - 125.0) / 112.5)
    codes = {w["code"] for w in result.get("warnings", [])}
    assert "margin_of_safety_recomputed" in codes


def test_margen_que_ya_cuadra_no_se_toca_ni_avisa():
    result = _result(expected_value=112.5, margin_of_safety=(112.5 - 125.0) / 112.5)
    apply_valuation_guardrails(result)
    assert result["margin_of_safety"] == pytest.approx((112.5 - 125.0) / 112.5)
    codes = {w["code"] for w in result.get("warnings", [])}
    assert "margin_of_safety_recomputed" not in codes


def test_sin_esperado_no_hay_margen():
    result = _result(expected_value=None, margin_of_safety=0.40)
    apply_valuation_guardrails(result)
    assert result["margin_of_safety"] is None
    codes = {w["code"] for w in result.get("warnings", [])}
    assert "margin_without_expected_value" in codes


def test_margen_fuera_de_banda_queda_nd():
    result = _result(
        bear_value=5.0, base_value=10.0, bull_value=15.0,
        expected_value=10.0, current_price=125.0, margin_of_safety=-0.50,
        scenario_probabilities={"bear": 0.25, "base": 0.5, "bull": 0.25},
    )
    apply_valuation_guardrails(result)
    assert result["margin_of_safety"] is None


# --- 3. DCA techado por margen ----------------------------------------------


def _verdict(level=4, touched=4):
    return MonthlyVerdict(
        period="2026-12",
        level=level,
        status="forming",
        signal_date=date(2026, 12, 19),
        close=10.0,
        metrics={"signal": "combined"},
        level_prices={"2x": 12.0, "3x": 11.0, "4x": 10.0},
        touched_level=touched,
    )


def test_umbrales_coinciden_con_proveedor_de_valoracion():
    for margin in (-0.5, 0.0, 0.19, 0.20, 0.34, 0.35, 0.49, 0.50, 0.80):
        assert margin_cap_level(margin) == margin_to_level(margin)
    assert VALUATION_MARGIN_THRESHOLDS == (0.20, 0.35, 0.50)


def test_4x_sin_margen_sale_1x_declarado():
    capped = cap_verdict_by_margin(_verdict(), -0.25, source="motor", publishable=True)
    assert capped.level == 1
    assert capped.touched_level is None
    assert capped.metrics["technical_level"] == 4
    assert capped.metrics["valuation_margin"] == pytest.approx(-0.25)
    assert capped.metrics["valuation_cap_level"] == 1


def test_margen_profundo_sostiene_el_4x():
    capped = cap_verdict_by_margin(_verdict(), 0.55, source="tesis", publishable=True)
    assert capped.level == 4
    assert capped.metrics["valuation_cap_level"] == 4


def test_margen_intermedio_techa_en_su_nivel():
    assert cap_verdict_by_margin(_verdict(), 0.40).level == 3
    assert cap_verdict_by_margin(_verdict(), 0.25).level == 2


def test_sin_margen_conocido_no_se_inventa_techo():
    verdict = _verdict()
    assert cap_verdict_by_margin(verdict, None) is verdict
    assert cap_verdict_by_margin(verdict, float("nan")) is verdict


def test_recortes_no_se_techan():
    verdict = _verdict(level=-2, touched=None)
    assert cap_verdict_by_margin(verdict, 0.60) is verdict
