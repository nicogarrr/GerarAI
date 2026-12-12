"""A24 motor: escenarios negativos no publicables en todos los motores.

standard_dcf ya aplicaba la convencion d2656966, pero pre_revenue
ordinario/especulativo (el tipo de ASTS), SOTP y relativos salian por
apply_publication_blockers con bear/base/esperado negativos como cifra.
Tras flag apagado: identico. Encendido: N/D explicado, sin margen.
"""

from app.valuation.engines.base import normalize_negative_scenarios


def _result(**over):
    base = {
        "status": "ok",
        "publishable": True,
        "bear_value": -4.0,
        "base_value": -1.0,
        "bull_value": 20.0,
        "expected_value": 3.0,
        "margin_of_safety": 0.5,
        "listed_share_values": {"bear": -4.0, "base": -1.0, "bull": 20.0, "expected": 3.0},
        "trace": {},
    }
    base.update(over)
    return base


def test_flag_apagado_identico():
    result = _result()
    assert normalize_negative_scenarios(result, enabled=False)["bear_value"] == -4.0
    assert normalize_negative_scenarios(result, enabled=False)["expected_value"] == 3.0


def test_base_negativo_esperado_solo_alcista_es_nd():
    out = normalize_negative_scenarios(_result(), enabled=True)
    assert out["bear_value"] is None and out["base_value"] is None
    assert out["bull_value"] == 20.0
    assert out["expected_value"] is None
    assert out["margin_of_safety"] is None
    assert out["publishable"] is False and out["status"] == "partial"
    assert out["listed_share_values"]["expected"] is None
    assert out["trace"]["raw_scenario_values"]["base"] == -1.0
    assert "alcista" in out["scenario_notes"]["expected"]


def test_esperado_negativo_es_nd_pero_base_positivo_se_conserva():
    out = normalize_negative_scenarios(
        _result(bear_value=-9.0, base_value=2.0, bull_value=3.0, expected_value=-0.5),
        enabled=True,
    )
    assert out["bear_value"] is None
    assert out["base_value"] == 2.0 and out["bull_value"] == 3.0
    assert out["expected_value"] is None and out["margin_of_safety"] is None


def test_bear_negativo_con_base_y_esperado_positivos_no_bloquea():
    out = normalize_negative_scenarios(
        _result(bear_value=-2.0, base_value=10.0, bull_value=20.0, expected_value=11.0),
        enabled=True,
    )
    assert out["bear_value"] is None
    assert out["expected_value"] == 11.0
    assert out["margin_of_safety"] == 0.5
    assert out["publishable"] is True


def test_todo_positivo_sin_cambio():
    out = normalize_negative_scenarios(
        _result(bear_value=1.0, base_value=2.0, bull_value=3.0, expected_value=2.0),
        enabled=True,
    )
    assert out["bear_value"] == 1.0 and "scenario_notes" not in out
