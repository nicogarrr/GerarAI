"""Tests unitarios de calculo puro de `app.valuation.scenario_model`.

Sin BD, sin red: ponderacion probabilistica de escenarios.
"""

from __future__ import annotations

import math

import pytest

from app.valuation.scenario_model import (
    Scenario,
    probabilities_foot_to_expected,
    probability_weighted_value,
)


def test_valor_esperado_ponderado_con_probabilidades_normales():
    result = probability_weighted_value(
        [
            Scenario("bear", 0.2, 10.0),
            Scenario("base", 0.5, 20.0),
            Scenario("bull", 0.3, 30.0),
        ]
    )
    assert result["expected_value"] == pytest.approx(21.0)
    assert result["trace"]["method"] == "probability_weighted_scenario"
    assert result["trace"]["probability_sum"] == pytest.approx(1.0)


def test_probabilidades_que_no_suman_uno_no_se_renormalizan():
    # Validación suma-1 unificada: solo se renormaliza el redondeo.
    with pytest.raises(ValueError, match="sum to 2.7"):
        probability_weighted_value(
            [
                Scenario("bear", 0.9, 10.0),
                Scenario("base", 0.9, 20.0),
                Scenario("bull", 0.9, 30.0),
            ]
        )
    result = probability_weighted_value(
        [
            Scenario("bear", 0.33, 10.0),
            Scenario("base", 0.33, 20.0),
            Scenario("bull", 0.33, 30.0),
        ]
    )
    assert result["trace"]["probability_sum"] == pytest.approx(0.99)
    assert sum(row["probability"] for row in result["scenarios"]) == pytest.approx(1.0)


def test_lista_vacia_lanza():
    with pytest.raises(ValueError, match="at least one scenario is required"):
        probability_weighted_value([])


def test_probabilidades_no_positivas_lanzan():
    with pytest.raises(ValueError, match="sum to 0"):
        probability_weighted_value([Scenario("a", 0.0, 10.0), Scenario("b", 0.0, 20.0)])
    with pytest.raises(ValueError, match=r"outside \[0, 1\]"):
        probability_weighted_value([Scenario("a", -1.0, 10.0), Scenario("b", -2.0, 20.0)])


def test_probabilidad_negativa_parcial_lanza():
    with pytest.raises(ValueError, match=r"outside \[0, 1\]"):
        probability_weighted_value(
            [Scenario("a", -0.5, 10.0), Scenario("b", 1.5, 20.0)]
        )


def test_escenario_unico_exige_probabilidad_uno():
    with pytest.raises(ValueError, match="sum to 0.37"):
        probability_weighted_value([Scenario("solo", 0.37, 42.0)])
    result = probability_weighted_value([Scenario("solo", 1.0, 42.0)])
    assert result["expected_value"] == pytest.approx(42.0)


def test_valores_negativos_y_cero_son_validos():
    result = probability_weighted_value(
        [
            Scenario("quiebra", 0.5, -10.0),
            Scenario("nulo", 0.25, 0.0),
            Scenario("recuperacion", 0.25, 5.0),
        ]
    )
    assert result["expected_value"] == pytest.approx(-3.75)
    assert math.isfinite(result["expected_value"])


def test_valores_extremos_no_desbordan_el_ponderado():
    result = probability_weighted_value(
        [Scenario("cisne", 0.01, 1e12), Scenario("base", 0.99, 1.0)]
    )
    assert result["expected_value"] == pytest.approx(0.01 * 1e12 + 0.99 * 1.0)
    assert math.isfinite(result["expected_value"])


def test_escenarios_devueltos_conservan_nombre_y_valor():
    result = probability_weighted_value([Scenario("a", 0.25, 3.0), Scenario("b", 0.75, 9.0)])
    assert [row["name"] for row in result["scenarios"]] == ["a", "b"]
    assert [row["value_per_share"] for row in result["scenarios"]] == [3.0, 9.0]


def test_cuadre_no_renormaliza_un_reparto_que_no_suma_uno():
    valores = {"bear": 10.0, "base": 20.0, "bull": 30.0}
    assert probabilities_foot_to_expected(
        {"bear": 0.25, "base": 0.5, "bull": 0.25}, valores, 20.0
    )
    # 0,1/0,1/0,1 renormalizado daría 20,0: no cuadra, es otro reparto.
    assert not probabilities_foot_to_expected(
        {"bear": 0.1, "base": 0.1, "bull": 0.1}, valores, 20.0
    )


@pytest.mark.parametrize("valor", [math.nan, math.inf, -math.inf, True])
def test_valor_de_escenario_no_finito_no_produce_esperado(valor):
    # La probabilidad ya se validaba finita; el valor no: un escenario
    # NaN/inf devolvía un esperado NaN/inf en silencio en vez de que
    # quien llama declare el N/D.
    with pytest.raises(ValueError, match="value_per_share"):
        probability_weighted_value(
            [Scenario("bear", 0.5, valor), Scenario("base", 0.5, 20.0)]
        )
