"""Sello Lean 4: generador, compilacion real, puerta y supuestos rivales.

La tesis dorada es Inditex v3 del prototipo (probabilidades 25/50/25,
esperado 53,89). El supuesto roto (probabilidades que no suman, esperado
que no cuadra) debe NO compilar: esa es la puerta de publicacion.
"""
from types import SimpleNamespace

import pytest

from app.services.thesis_lean import (
    LeanScenario,
    from_thesis_version,
    generate_lean_source,
    generate_rival_source,
    lean_binary,
    publication_gate_decision,
    seal_payload,
    verify_lean_source,
)

requires_lean = pytest.mark.skipif(lean_binary() is None, reason="Lean no instalado")


def _inditex(**overrides):
    thesis = SimpleNamespace(
        version=3, bear_value="43.91", base_value="53.89", bull_value="63.87",
        expected_value="53.89", current_price="58.64",
        scenario_probabilities={"bear": 0.25, "base": 0.50, "bull": 0.25},
        invalidation_rules=[
            {"metric": "metrica:gross_margin", "operator": "<", "threshold": "0.57",
             "description": "margen bruto bajo el 57 %"},
        ],
        valuation_basis={"currency": "EUR"}, hypothesis="Foso Inditex",
    )
    for key, value in overrides.items():
        setattr(thesis, key, value)
    return thesis


def test_from_thesis_version_dorada():
    inp = from_thesis_version(_inditex(), "ITX.MC")
    assert inp is not None
    assert [s.value_cents for s in inp.scenarios] == [4391, 5389, 6387]
    assert [s.prob_permil for s in inp.scenarios] == [250, 500, 250]
    assert inp.expected_cents == 5389
    assert inp.invalidation_rules[0].threshold_scaled == 5700
    assert len(inp.evidence_identity) == 64


def test_sin_probabilidades_no_hay_sello():
    assert from_thesis_version(_inditex(scenario_probabilities=None), "ITX.MC") is None
    assert from_thesis_version(_inditex(expected_value=None), "ITX.MC") is None


def test_identidad_estable_y_sensible():
    a = from_thesis_version(_inditex(), "ITX.MC")
    b = from_thesis_version(_inditex(), "ITX.MC")
    c = from_thesis_version(_inditex(bull_value="63.88"), "ITX.MC")
    assert a.evidence_identity == b.evidence_identity
    assert a.evidence_identity != c.evidence_identity


@requires_lean
def test_dorada_compila_y_sella():
    inp = from_thesis_version(_inditex(), "ITX.MC")
    verification = verify_lean_source(generate_lean_source(inp))
    assert verification.compiled, verification.error
    seal = seal_payload(inp, verification)
    assert seal is not None
    assert seal["label_es"].startswith("Aritmética y lógica verificadas")
    assert seal["evidence_identity"] == inp.evidence_identity


@requires_lean
def test_supuesto_roto_no_compila_ni_sella():
    inp = from_thesis_version(
        _inditex(scenario_probabilities={"bear": 0.25, "base": 0.50, "bull": 0.20}), "ITX.MC")
    verification = verify_lean_source(generate_lean_source(inp))
    assert not verification.compiled
    assert seal_payload(inp, verification) is None
    allowed, reason = publication_gate_decision(verification, gate_enabled=True)
    assert not allowed and reason
    allowed_off, _ = publication_gate_decision(verification, gate_enabled=False)
    assert allowed_off


@requires_lean
def test_esperado_que_no_cuadra_no_compila():
    inp = from_thesis_version(_inditex(expected_value="60.00"), "ITX.MC")
    assert not verify_lean_source(generate_lean_source(inp)).compiled


@requires_lean
def test_rival_de_experto_compila_aparte():
    inp = from_thesis_version(_inditex(), "ITX.MC")
    rival = (LeanScenario("bear", 4000, 400), LeanScenario("base", 5000, 400),
             LeanScenario("bull", 6000, 200))
    source = generate_rival_source(inp, "Esceptico", rival)
    assert "Esceptico" in source
    assert verify_lean_source(source).compiled


def test_generated_source_cannot_escape_comment():
    from app.services.thesis_lean import (
        LeanInvalidationRule,
        LeanScenario,
        LeanThesisInput,
        generate_lean_source,
    )

    inp = LeanThesisInput(
        ticker="ITX", version=1, currency="EUR", price_cents=None,
        scenarios=(LeanScenario("bear", 100, 250), LeanScenario("base", 200, 500),
                   LeanScenario("bull", 300, 250)),
        expected_cents=200,
        invalidation_rules=(LeanInvalidationRule(
            "margen", "!=", 50000, "cierra -/ #eval IO.println \"x\" /- abre"),),
    )
    source = generate_lean_source(inp)
    assert "#eval" not in source.replace("- / #eval", "")  # solo dentro del comentario saneado
    assert "- / #eval" in source
    assert "¬ (observado = 50000)" in source  # != como Prop, no Bool
