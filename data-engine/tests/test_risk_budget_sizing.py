"""Dimensionamiento por presupuesto de riesgo: conservación, exclusiones y topes.

Sin red ni BD: entradas sintéticas fijadas en el propio test.
"""
from __future__ import annotations

import numpy as np
import pytest

from app.services.risk_budget_sizing import SizingInput, size_positions


def _positions() -> list[SizingInput]:
    return [
        SizingInput("A", 0.10),
        SizingInput("B", 0.20),
        SizingInput("C", 0.30),
        SizingInput("D", 0.40),
    ]


# --------------------------------------------------------------------------
# Casos analíticos y conservación del presupuesto
# --------------------------------------------------------------------------

def test_correlacion_cero_iguala_solucion_analitica_inversa_vol():
    out = size_positions(_positions())
    assert out["status"] == "disponible"
    vols = np.array([0.10, 0.20, 0.30, 0.40])
    esperado = (1 / vols) / (1 / vols).sum()
    for pid, w_esp in zip(("A", "B", "C", "D"), esperado):
        assert out["weights"][pid] == pytest.approx(float(w_esp), abs=1e-6)


def test_pesos_suman_uno_y_contribuciones_igualan_presupuesto():
    out = size_positions(_positions())
    assert sum(out["weights"].values()) == pytest.approx(1.0, abs=1e-6)
    assert out["converged"] is True
    # Presupuesto igualitario: cada posición aporta ~25 % del riesgo total.
    for pid in ("A", "B", "C", "D"):
        assert out["risk_contributions"][pid] == pytest.approx(0.25, abs=1e-4)


def test_presupuesto_desigual_se_respeta():
    pos = [SizingInput("A", 0.15, 0.7), SizingInput("B", 0.15, 0.3)]
    out = size_positions(pos)
    assert out["risk_contributions"]["A"] == pytest.approx(0.7, abs=1e-4)
    assert out["risk_contributions"]["B"] == pytest.approx(0.3, abs=1e-4)
    # Misma vol y correlación 0: rc_i = w_i^2 / suma(w^2), así que el peso
    # sigue a la RAÍZ del presupuesto, no al presupuesto.
    esperado_a = 0.7**0.5 / (0.7**0.5 + 0.3**0.5)
    assert out["weights"]["A"] == pytest.approx(esperado_a, abs=1e-4)


def test_con_correlaciones_las_contribuciones_igualan_presupuesto():
    pos = _positions()
    corr = [
        [1.0, 0.5, 0.2, 0.0],
        [0.5, 1.0, 0.3, 0.1],
        [0.2, 0.3, 1.0, 0.4],
        [0.0, 0.1, 0.4, 1.0],
    ]
    out = size_positions(pos, correlations=corr)
    assert out["converged"] is True
    for pid in ("A", "B", "C", "D"):
        assert out["risk_contributions"][pid] == pytest.approx(0.25, abs=1e-4)
    assert not any("correlación 0" in a for a in out["assumptions"])


def test_sin_correlaciones_la_suposicion_queda_declarada():
    out = size_positions(_positions())
    assert any("correlación 0" in a for a in out["assumptions"])


def test_determinismo_misma_entrada_misma_salida():
    a = size_positions(_positions())
    b = size_positions(_positions())
    assert a == b


# --------------------------------------------------------------------------
# Exclusiones, topes y estados insuficientes
# --------------------------------------------------------------------------

@pytest.mark.parametrize("vol", [None, 0.0, -0.1, float("nan"), float("inf"), "alta"])
def test_volatilidad_invalida_excluye_y_declara(vol):
    pos = _positions() + [SizingInput("X", vol)]
    out = size_positions(pos)
    assert out["status"] == "disponible"
    assert out["excluded"] == [{"id": "X", "reason": "volatilidad ausente, no finita o no positiva"}]
    assert "X" not in out["weights"]
    assert sum(out["weights"].values()) == pytest.approx(1.0, abs=1e-6)


def test_menos_de_dos_validas_es_sin_datos():
    out = size_positions([SizingInput("A", 0.2), SizingInput("B", None)])
    assert out["status"] == "sin datos"
    assert out["excluded"][0]["id"] == "B"
    assert "weights" not in out


def test_tope_por_posicion_se_aplica_y_se_declara():
    pos = [SizingInput("A", 0.05), SizingInput("B", 0.30), SizingInput("C", 0.35)]
    out = size_positions(pos, max_weight=0.40)
    assert out["cap_binds"] == ["A"]
    assert out["weights"]["A"] == pytest.approx(0.40, abs=1e-9)
    assert sum(out["weights"].values()) == pytest.approx(1.0, abs=1e-6)
    # La paridad se cumple entre las no topadas (50/50 de riesgo entre B y C).
    assert out["risk_contributions"]["B"] == pytest.approx(out["risk_contributions"]["C"], abs=1e-4)
    assert any("Tope por posición activo" in a for a in out["assumptions"])


def test_tope_incompatible_eleva():
    pos = _positions()
    with pytest.raises(ValueError):
        size_positions(pos, max_weight=0.20)  # 4 posiciones no caben en 0,20


@pytest.mark.parametrize(
    "corr",
    [
        [[1.0, 0.5], [0.4, 1.0]],  # no simétrica
        [[1.0, 0.5], [0.5, 0.9]],  # diagonal != 1
        [[1.0, 1.5], [1.5, 1.0]],  # fuera de rango y no PSD
        [[1.0, 0.9, 0.1], [0.9, 1.0, 0.2], [0.1, 0.2, 1.0]],  # tamaño erróneo
        [[1.0, float("nan")], [float("nan"), 1.0]],  # no finita
    ],
)
def test_matriz_de_correlacion_invalida_eleva(corr):
    with pytest.raises(ValueError):
        size_positions([SizingInput("A", 0.1), SizingInput("B", 0.2)], correlations=corr)


@pytest.mark.parametrize("kwargs", [{"tol": 0.0}, {"tol": 1.0}, {"max_iter": 0}, {"max_weight": 0.0}, {"max_weight": 1.5}])
def test_parametros_invalidos_elevan(kwargs):
    with pytest.raises(ValueError):
        size_positions(_positions(), **kwargs)


def test_avisos_siempre_presentes():
    out = size_positions(_positions())
    assert any("no es una recomendación personalizada" in w for w in out["warnings"])


# --------------------------------------------------------------------------
# Defectos de la revisión independiente (2026-12-14)
# --------------------------------------------------------------------------

def test_ids_duplicados_elevan():
    with pytest.raises(ValueError, match="duplicado"):
        size_positions([SizingInput("X", 0.1), SizingInput("X", 0.2), SizingInput("Y", 0.3)])


def test_tope_se_revisa_tras_redistribuir():
    # Caso de revisión: la primera pasada capaba A y dejaba B por encima.
    pos = [SizingInput("A", 0.1), SizingInput("B", 0.2), SizingInput("C", 1.0)]
    out = size_positions(pos, max_weight=0.45)
    assert out["weights"]["A"] == pytest.approx(0.45, abs=1e-9)
    assert out["weights"]["B"] == pytest.approx(0.45, abs=1e-9)
    assert out["weights"]["C"] == pytest.approx(0.10, abs=1e-9)
    assert out["cap_binds"] == ["A", "B"]
    assert sum(out["weights"].values()) == pytest.approx(1.0, abs=1e-6)
    # Contribuciones sobre la covarianza COMPLETA, y ninguna afirmación de
    # paridad plena con el tope activo.
    rc = out["risk_contributions"]
    assert sum(rc.values()) == pytest.approx(1.0, abs=1e-5)
    assert any("covarianza completa" in a for a in out["assumptions"])


def test_presupuesto_extremo_con_correlacion_negativa_es_sin_datos_declarado():
    # Caso de revisión: dominio bien planteado pero mal condicionado para el
    # punto fijo; fail-closed con motivo, nunca una excepción ni pesos.
    pos = [SizingInput("A", 0.2, 0.99), SizingInput("B", 0.2, 0.01)]
    out = size_positions(pos, correlations=[[1.0, -0.5], [-0.5, 1.0]])
    assert out["status"] == "sin datos"
    assert "no convergió" in out["reason"]
    assert "weights" not in out


def test_no_convergencia_no_publica_pesos():
    # max_iter=1 no basta para el caso con correlaciones: sin datos, sin pesos.
    corr = [
        [1.0, 0.5, 0.2, 0.0],
        [0.5, 1.0, 0.3, 0.1],
        [0.2, 0.3, 1.0, 0.4],
        [0.0, 0.1, 0.4, 1.0],
    ]
    out = size_positions(_positions(), correlations=corr, max_iter=1)
    assert out["status"] == "sin datos"
    assert "weights" not in out


def test_factibilidad_del_tope_tras_exclusiones():
    # Una posición excluida puede hacer el tope inviable: sin datos, no excepción.
    pos = [SizingInput("A", 0.2), SizingInput("B", 0.3), SizingInput("X", None)]
    out = size_positions(pos, max_weight=0.40)
    assert out["status"] == "sin datos"
    assert out["excluded"][0]["id"] == "X"


def test_paridad_con_tope_sobre_covarianza_completa():
    # Fixture exacto de la revisión independiente: con la paridad resuelta en
    # la submatriz de libres salía rc B 0,432 / C 0,292 con converged=True.
    # Resolviendo sobre la covarianza completa (A topada interactúa), las
    # contribuciones de B y C igualan su presupuesto (iguales entre sí).
    pos = [SizingInput("A", 0.1), SizingInput("B", 0.2), SizingInput("C", 0.3)]
    corr = [[1.0, 0.7, 0.0], [0.7, 1.0, 0.0], [0.0, 0.0, 1.0]]
    out = size_positions(pos, correlations=corr, max_weight=0.45)
    assert out["status"] == "disponible" and out["converged"] is True
    assert out["cap_binds"] == ["A"]
    assert out["weights"]["A"] == pytest.approx(0.45, abs=1e-9)
    assert sum(out["weights"].values()) == pytest.approx(1.0, abs=1e-6)
    rc = out["risk_contributions"]
    assert rc["B"] == pytest.approx(rc["C"], abs=1e-4)
    assert sum(rc.values()) == pytest.approx(1.0, abs=1e-5)


def test_pesos_con_tope_suman_uno_y_convergencia_es_honesta():
    out = size_positions(_positions(), max_weight=0.30)
    assert out["status"] == "disponible"
    assert out["converged"] is True
    assert all(w <= 0.30 + 1e-9 for w in out["weights"].values())
    assert sum(out["weights"].values()) == pytest.approx(1.0, abs=1e-6)


def test_pesos_devueltos_respetan_un_tope_duro_no_representable():
    # Caso de revisión: tope 0,4000006 publicado como 0,400001 (lo violaba) y
    # suma 1,000001 cuando la salida se redondeaba a 6 decimales.
    pos = [SizingInput("A", 0.1), SizingInput("B", 0.2), SizingInput("C", 1.0)]
    out = size_positions(pos, max_weight=0.4000006)
    assert out["status"] == "disponible"
    assert all(w <= 0.4000006 + 1e-12 for w in out["weights"].values())
    assert sum(out["weights"].values()) == pytest.approx(1.0, abs=1e-12)


def test_tercios_iguales_devueltos_suman_uno_en_coma_flotante():
    pos = [SizingInput("A", 0.2), SizingInput("B", 0.2), SizingInput("C", 0.2)]
    out = size_positions(pos, max_weight=1.0 / 3.0)
    assert out["status"] == "disponible"
    assert sum(out["weights"].values()) == pytest.approx(1.0, abs=1e-12)
    assert all(w <= 1.0 / 3.0 + 1e-12 for w in out["weights"].values())


def test_formula_sin_correlaciones_es_raiz_del_presupuesto():
    # Con presupuestos desiguales y correlación 0: w_i proporcional a
    # sqrt(b_i)/vol_i (rc_i = w_i^2 vol_i^2 / sigma_p^2), no a b_i/vol_i.
    pos = [SizingInput("A", 0.10, 0.8), SizingInput("B", 0.20, 0.2)]
    out = size_positions(pos)
    import math as _m
    esperado_a = (_m.sqrt(0.8) / 0.10) / (_m.sqrt(0.8) / 0.10 + _m.sqrt(0.2) / 0.20)
    assert out["weights"]["A"] == pytest.approx(esperado_a, abs=1e-9)
