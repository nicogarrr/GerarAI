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
    assert seal["label_es"] == "Aritmética y lógica verificadas, supuestos a la vista (Lean 4)"
    assert seal["proof_schema"] == 2
    assert seal["proof_url"] == f"/api/thesis/ITX.MC/lean?sha256={verification.sha256}"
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


@pytest.mark.parametrize(
    ("weights", "probs"),
    [
        ((0.25, 0.5, 0.25), (250, 500, 250)),
        ((1, 49, 50), (10, 490, 500)),
        ((25, 50, 25), (250, 500, 250)),
        ((0, 1, 0), (0, 1000, 0)),
    ],
)
def test_one_unit_for_all_weights(weights, probs):
    thesis = _inditex(scenario_probabilities=dict(zip(("bear", "base", "bull"), weights, strict=True)))
    inp = from_thesis_version(thesis, "ITX.MC")
    assert inp is not None
    assert tuple(s.prob_permil for s in inp.scenarios) == probs


@pytest.mark.parametrize(
    "bad", [True, -0.01, 101, "NaN", "Infinity", "", "1e-120", "0.2500000000000000001", None],
)
def test_no_silent_rounding_or_invalid_inputs(bad):
    thesis = _inditex(scenario_probabilities={"bear": bad, "base": .50, "bull": .25})
    assert from_thesis_version(thesis, "ITX.MC") is None


def test_precise_weights_change_the_hash_and_if_needed_the_proof_not_the_facts():
    a = from_thesis_version(_inditex(), "ITX.MC")
    b = from_thesis_version(
        _inditex(scenario_probabilities={"bear": .2501, "base": .4998, "bull": .2501}), "ITX.MC",
    )
    assert a and b
    assert a.evidence_identity != b.evidence_identity
    source = generate_lean_source(b)
    assert "250100000000000000" in source and "499800000000000000" in source
    assert "theorem diferencia_precio : esperadoPersistido - precioPersistido = -47500" in source
    assert "def regla0" in source and "theorem invalidacion_" not in source


def test_precise_weights_archive_only_rounds_in_the_original_download():
    import hashlib

    from app.services.thesis_lean import regenerate_sealed_source

    # SHA de un artefacto v1 compilado antes del cambio. Una nueva tesis
    # nunca debe recibir el sello viejo por caer en la misma milésima.
    old = "cc186a4c12cecccc63d7c7b2d30af29f136d40d6d7b9c97eb943b0879181b3dd"
    thesis = _inditex(scenario_probabilities={"bear": .2504, "base": .50, "bull": .2504})
    archived = regenerate_sealed_source(thesis, "ITX.MC", {"sha256": old})
    assert archived and hashlib.sha256(archived.encode()).hexdigest() == old
    inp = from_thesis_version(thesis, "ITX.MC")
    assert inp and hashlib.sha256(generate_lean_source(inp).encode()).hexdigest() != old
    assert regenerate_sealed_source(thesis, "ITX.MC", {"proof_schema": 99}) is None


def test_mismatched_compiled_hash_is_not_a_seal():
    from app.services.thesis_lean import LeanVerification

    inp = from_thesis_version(_inditex(), "ITX.MC")
    assert inp
    with pytest.raises(ValueError, match="no corresponde"):
        seal_payload(inp, LeanVerification(True, "a" * 64))


def test_an_unidentified_executable_succeeding_is_not_a_compiler(monkeypatch):
    from app.services import thesis_lean

    calls = []

    def fake_version(argv, **kwargs):
        calls.append(argv)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(thesis_lean, "lean_binary", lambda: "not-lean")
    monkeypatch.setattr(thesis_lean.subprocess, "run", fake_version)
    result = verify_lean_source("theorem test : True := trivial")
    assert not result.compiled and "Lean 4" in result.error
    assert calls == [["not-lean", "--version"]]


@requires_lean
@pytest.mark.parametrize(
    ("weights", "valid"),
    [
        ((.2504, .5000, .2504), False),  # v1 certificaba 100,08 %
        ((.25, 50, .25), False),  # v1 mezclaba dos escalas
        ((.2504, .4992, .2504), True),  # v1 rechazaba este 100 % válido
        ((.25000000000000006, .5, .25), True),  # ruido binario del motor
        (("0.25000000000000006", "0.5", "0.25"), False),  # texto decimal exacto
        ((.250000000000002, .5, .25), False),  # fuera de la cota 1e-15
    ],
)
def test_real_lean_checks_persisted_weights(weights, valid):
    thesis = _inditex(scenario_probabilities=dict(zip(("bear", "base", "bull"), weights, strict=True)))
    inp = from_thesis_version(thesis, "ITX.MC")
    assert inp
    verification = verify_lean_source(generate_lean_source(inp))
    assert verification.compiled is valid, verification.error
    if not valid:
        assert verification.error and "sumaProb" in verification.error
    assert (seal_payload(inp, verification) is not None) is valid


@requires_lean
@pytest.mark.parametrize(
    ("amounts", "expected", "valid"),
    [
        (("10.0000", "10.0000", "10.0000"), "10.0050", True),
        (("10.0000", "10.0000", "10.0000"), "10.0051", False),
        (("10.0004", "10.0003", "10.0002"), "10.0003", False),
        (("10.0049", "10.0049", "10.0049"), "10.0051", True),
    ],
)
def test_real_lean_does_not_round_each_amount_before_testing_order_or_value(amounts, expected, valid):
    thesis = _inditex(bear_value=amounts[0], base_value=amounts[1], bull_value=amounts[2],
                      expected_value=expected)
    inp = from_thesis_version(thesis, "ITX.MC")
    assert inp
    result = verify_lean_source(generate_lean_source(inp))
    assert result.compiled is valid, result.error
    if not valid:
        assert result.error and "decide" in result.error


def test_explicit_missing_lean_does_not_fall_back_to_another_install(monkeypatch, tmp_path):
    from app.services import thesis_lean

    monkeypatch.setenv("THESIS_LEAN_BIN", str(tmp_path / "unavailable"))
    monkeypatch.setattr(thesis_lean.shutil, "which", lambda name: "/another/lean")
    assert lean_binary() is None
    outcome = verify_lean_source("theorem test : True := trivial")
    assert not outcome.compiled and "sin sello" in outcome.error


def test_timeout_total_acotado_y_etiqueta_exacta():
    from app.services import thesis_lean

    assert thesis_lean.bounded_timeout(120) == thesis_lean.LEAN_MAX_TIMEOUT_SECONDS
    assert thesis_lean.bounded_timeout(0) == thesis_lean.LEAN_TIMEOUT_SECONDS
    assert thesis_lean.bounded_timeout(-5) == thesis_lean.LEAN_TIMEOUT_SECONDS
    assert thesis_lean.bounded_timeout(float("nan")) == thesis_lean.LEAN_TIMEOUT_SECONDS
    assert thesis_lean.bounded_timeout("no-es-numero") == thesis_lean.LEAN_TIMEOUT_SECONDS
    assert thesis_lean.bounded_timeout(7.5) == 7.5
    # Orden del dueño: el sello dice esto y nunca «tesis verdadera».
    assert thesis_lean.SEAL_LABEL_ES == (
        "Aritmética y lógica verificadas, supuestos a la vista (Lean 4)"
    )
    assert "verdadera" not in thesis_lean.SEAL_LABEL_ES


def test_compilacion_vencida_no_sella_y_no_hereda_secretos(monkeypatch):
    """Sonda ok + compilación que vence: compiled=False, sin sello, y el
    subproceso no recibe el entorno del proceso (claves LLM/BD fuera)."""
    from app.services import thesis_lean

    monkeypatch.setenv("OPENCODE_GO_API_KEY", "no-debe-viajar")
    monkeypatch.setattr(thesis_lean, "lean_binary", lambda: "/opt/lean/bin/lean")
    thesis_lean._VERSION_CACHE.clear()
    seen = []

    def fake_run(argv, **kwargs):
        seen.append((argv, kwargs))
        if argv[1] == "--version":
            return SimpleNamespace(
                returncode=0, stdout="Lean (version 4.36.0, x86_64)\n", stderr=""
            )
        raise thesis_lean.subprocess.TimeoutExpired(argv, kwargs["timeout"])

    monkeypatch.setattr(thesis_lean.subprocess, "run", fake_run)
    result = verify_lean_source("theorem t : True := trivial", timeout=120)
    assert not result.compiled
    assert "sin sello" in result.error and "30" in result.error
    # Presupuesto total con techo: ningún timeout supera 30 s.
    assert all(kwargs["timeout"] <= 30 for _argv, kwargs in seen)
    for _argv, kwargs in seen:
        assert "OPENCODE_GO_API_KEY" not in kwargs["env"]
        assert set(kwargs["env"]) <= {
            "PATH", "HOME", "TMPDIR", "LANG", "LC_ALL",
            "LEAN_PATH", "LEAN_SRC_PATH", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH",
        }
    thesis_lean._VERSION_CACHE.clear()


def test_pesos_recuperados_de_la_traza_esquema3():
    """Histórico 2026-12-16: valores/esperado del motor, pesos persistidos
    de otro modelo. Con los pesos de la traza cuadra a medio céntimo sin
    relajar la proposición, y el fichero/sello declaran la procedencia."""
    import hashlib

    from app.services.thesis_lean import (
        LeanVerification,
        expected_foots,
        regenerate_sealed_source,
    )

    thesis = _inditex(
        bear_value="95.1682", base_value="205.2477", bull_value="385.1303",
        expected_value="235.9206", current_price="121.3200",
        scenario_probabilities={
            "bear": 0.1428547029812883, "base": 0.635, "bull": 0.2221452970187117,
        },
    )
    persisted = from_thesis_version(thesis, "NEM")
    assert persisted is not None and not expected_foots(persisted)

    recovered = from_thesis_version(
        thesis, "NEM",
        probabilities={"bear": 0.13094939808, "base": 0.6184000000000001,
                       "bull": 0.25065060191999994},
        probability_source="valuation_trace", valuation_model_id=123,
    )
    assert recovered is not None and expected_foots(recovered)
    assert recovered.evidence_identity != persisted.evidence_identity

    source = generate_lean_source(recovered)
    assert "Pesos recuperados de la traza del motor" in source
    assert "NO son los pesos probados" in source
    verification = LeanVerification(
        True, hashlib.sha256(source.encode()).hexdigest(), None, 1, "Lean (version 4.36.0)"
    )
    seal = seal_payload(recovered, verification)
    assert seal["proof_schema"] == 3
    assert seal["probability_source"] == "valuation_trace"
    assert seal["valuation_model_id"] == 123
    # Regenerar desde el sello reproduce los mismos bytes (descarga).
    assert regenerate_sealed_source(thesis, "NEM", seal) == source
    # Sin pesos en el sello no hay regeneración v3.
    assert regenerate_sealed_source(thesis, "NEM", {**seal, "probabilities": None}) is None
