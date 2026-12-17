"""Frente C (valoración general, sin parche por ticker).

1. Deuda/múltiplos: la deuda neta canónica resta inversiones a corto
   plazo, así que ``net_debt < total_debt - cash`` es la definición
   correcta (emisor con mucha liquidez tipo BRK.B/PLTR), no un conflicto
   que deje EV/EBITDA y EV/ventas en N/D o tumbe la valoración de pares.
   Solo ``net_debt`` por encima del split es conflicto, y en
   ``derive_multiple`` sale como lectura N/D explicada, no excepción.
2. Escenarios: el orden bajista <= base <= alcista se juzga por pares
   presentes; un N/D retenido no absuelve una inversión publicada.
3. Notas N/D de escenarios declarados con etiqueta visible
   (bear/base/bull/expected), no solo con el nombre interno declarado.
"""
from __future__ import annotations

import pytest

from app.valuation.engines.scenario_engine import ScenarioValuationEngine
from app.valuation.guardrails import apply_valuation_guardrails
from app.valuation.relative_multiples import (
    RelativeMultipleError,
    derive_multiple,
    enterprise_value,
    implied_value,
)

# Deuda 100, caja 40, inversiones a corto 260 -> deuda neta canónica -200.
DEBT = {"total_debt": 100.0, "cash": 40.0, "net_debt": -200.0}


def test_ev_con_inversiones_a_corto_es_calculable():
    # Cap. 20*100=2000 + deuda neta -200 = 1800 (no 2060 del split sin STI).
    assert enterprise_value(price=20.0, shares=100.0, **DEBT) == pytest.approx(1800.0)
    reading = derive_multiple(
        "ev_to_ebitda", price=20.0, shares=100.0,
        fundamentals={"ebitda": 100.0}, **DEBT,
    )
    assert reading.status == "ok" and reading.value == pytest.approx(18.0)
    assert implied_value(
        kind="ev_to_ebitda", peer_multiple=18.0, fundamentals={"ebitda": 100.0},
        price=20.0, shares=100.0, **DEBT,
    ) == pytest.approx(20.0)


def test_deuda_neta_sobre_el_split_sigue_siendo_conflicto():
    conflict = {"total_debt": 200.0, "cash": 50.0, "net_debt": 900.0}
    with pytest.raises(RelativeMultipleError) as excinfo:
        enterprise_value(price=20.0, shares=100.0, **conflict)
    assert excinfo.value.missing_input == "net_debt_definition_conflict"
    # En derive_multiple es N/D explicado (un par roto no tumba el motor).
    reading = derive_multiple(
        "ev_to_sales", price=20.0, shares=100.0,
        fundamentals={"revenue": 1000.0}, **conflict,
    )
    assert reading.value is None and reading.status == "missing_denominator"
    assert reading.reason and "exceeds" in reading.reason


@pytest.mark.parametrize(
    ("bear", "base", "bull"),
    [
        (120.0, 100.0, None),   # bajista > base, alcista N/D
        (None, 100.0, 80.0),    # alcista < base, bajista N/D
        (120.0, None, 100.0),   # bajista > alcista, base N/D
    ],
)
def test_orden_escenarios_se_juzga_con_un_nd(bear, base, bull):
    result = {
        "bear_value": bear, "base_value": base, "bull_value": bull,
        "expected_value": 100.0, "current_price": 90.0, "trace": {},
    }
    out = apply_valuation_guardrails(result)
    assert "scenario_order_inverted" in out["publication_blockers"]
    warning = next(w for w in out["warnings"] if w["code"] == "scenario_order_inverted")
    assert "N/D" in warning["detail"]


@pytest.mark.parametrize(
    ("bear", "base", "bull"),
    [(None, 100.0, 140.0), (60.0, 100.0, None), (60.0, None, 140.0)],
)
def test_orden_correcto_con_un_nd_no_bloquea(bear, base, bull):
    result = {
        "bear_value": bear, "base_value": base, "bull_value": bull,
        "expected_value": 100.0, "current_price": 90.0, "trace": {},
    }
    out = apply_valuation_guardrails(result)
    assert "scenario_order_inverted" not in (out.get("publication_blockers") or [])


def test_notas_nd_escenarios_declarados_con_etiqueta_visible():
    engine = ScenarioValuationEngine()
    base = {
        "status": "ok", "publishable": True, "trace": {},
        "publication_blockers": [],
    }
    inputs = {
        "plan": object(), "revenue": 1000.0, "revenue_growth": 0.05,
        "fcf_margin": 0.10, "wacc": 0.09, "terminal_growth": 0.02,
        "net_debt": 0.0, "shares": 100.0,
        "minority_interest": 0.0, "preferred_stock": 0.0,
    }
    from app.valuation.engines.scenario_engine import ScenarioSpec

    specs = [
        ScenarioSpec("core", 0.6, "forward_multiple", -0.50, -0.20,
                     metric="revenue", multiple=0.1, year=1),
        ScenarioSpec("robotaxi", 0.4, "forward_multiple", -0.40, -0.10,
                     metric="revenue", multiple=0.1, year=1),
    ]
    out = engine._weighted_result(base, inputs, specs, entry={"source": "test"})
    # Ambos escenarios y el esperado salen no positivos: N/D explicados con
    # la etiqueta que pinta la ficha, no solo «core»/«robotaxi».
    assert out["bear_value"] is None and out["expected_value"] is None
    notes = out["scenario_notes"]
    assert "bajista" in notes["bear"] and "core" not in notes["bear"]
    assert "N/D" in notes["expected"]
