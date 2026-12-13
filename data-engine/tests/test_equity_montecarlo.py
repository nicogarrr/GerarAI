"""Monte Carlo de patrimonio: reproducibilidad, estados y supuestos declarados.

Sin red ni BD: series sintéticas deterministas generadas en el propio test.
"""
from __future__ import annotations

import math

import numpy as np
import pytest

from app.services.equity_montecarlo import (
    BASE_WARNINGS,
    MIN_SESSIONS,
    simulate_equity,
)


def _returns(n: int = 300, *, mu: float = 0.0004, sigma: float = 0.01, seed: int = 7) -> list[float]:
    rng = np.random.default_rng(seed)
    return list(rng.normal(mu, sigma, size=n))


# --------------------------------------------------------------------------
# Entradas insuficientes o inválidas: estado declarado, nunca una cifra
# --------------------------------------------------------------------------

def test_serie_corta_es_sin_datos():
    out = simulate_equity(_returns(MIN_SESSIONS - 1), seed=1)
    assert out["status"] == "sin datos"
    assert "min_sessions" in out and out["min_sessions"] == MIN_SESSIONS
    assert "terminal_percentiles" not in out


def test_serie_con_nan_o_inf_es_sin_datos():
    for bad in (float("nan"), float("inf"), -float("inf")):
        series = _returns()
        series[100] = bad
        assert simulate_equity(series, seed=1)["status"] == "sin datos"


def test_retorno_de_menos_100_es_sin_datos():
    series = _returns()
    series[50] = -1.0
    assert simulate_equity(series, seed=1)["status"] == "sin datos"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"paths": 99},
        {"paths": 10_001, "horizon_days": 500},  # 10_001*500 > 5M celdas
        {"horizon_days": 0},
        {"seed": -1},
        {"drift": "optimista"},
        {"contribution_amount": -100.0},
        {"goal_multiple": 0.0},
        {"bust_drawdown": -1.0},
        {"bust_drawdown": 0.1},
        {"rf_annual": 2.0},
    ],
)
def test_parametros_invalidos_elevan(kwargs):
    with pytest.raises(ValueError):
        simulate_equity(_returns(), **{"seed": 1, **kwargs})


# --------------------------------------------------------------------------
# Reproducibilidad y coherencia de la simulación
# --------------------------------------------------------------------------

def test_misma_semilla_misma_salida():
    a = simulate_equity(_returns(), seed=42, goal_multiple=1.2, bust_drawdown=-0.2)
    b = simulate_equity(_returns(), seed=42, goal_multiple=1.2, bust_drawdown=-0.2)
    assert a == b
    assert a["seed"] == 42


def test_semilla_distinta_cambia_el_resultado():
    a = simulate_equity(_returns(), seed=1)
    b = simulate_equity(_returns(), seed=2)
    assert a["terminal_percentiles"] != b["terminal_percentiles"]


def test_percentiles_ordenados_y_probabilidades_en_rango():
    out = simulate_equity(_returns(), seed=3, goal_multiple=1.5, bust_drawdown=-0.25)
    p = out["terminal_percentiles"]
    assert p["p5"] <= p["p25"] <= p["p50"] <= p["p75"] <= p["p95"]
    assert 0.0 <= out["prob_goal"] <= 1.0
    assert 0.0 <= out["prob_bust"] <= 1.0


def test_sin_volatilidad_camino_determinista_y_declarado():
    out = simulate_equity([0.001] * 300, seed=1, drift="historical")
    assert out["status"] == "disponible"
    expected = math.exp(math.log1p(0.001) * 252)
    assert out["terminal_percentiles"]["p50"] == pytest.approx(expected, rel=1e-4)
    assert out["terminal_percentiles"]["p5"] == out["terminal_percentiles"]["p95"]
    assert any("deterministas" in w for w in out["warnings"])


def test_aportaciones_elevan_el_patrimonio_terminal():
    base = simulate_equity(_returns(), seed=9, contribution_amount=0.0)
    con = simulate_equity(_returns(), seed=9, contribution_amount=0.01)
    assert con["total_contributed"] > 0.0
    for key in ("p5", "p50", "p95"):
        assert con["terminal_percentiles"][key] > base["terminal_percentiles"][key]
    exacto = 0.01 * (252 // 21)
    assert con["total_contributed"] == pytest.approx(exacto)


def test_deriva_historica_supera_a_cero_con_media_positiva():
    cero = simulate_equity(_returns(n=500, mu=0.002, sigma=0.005), seed=5, drift="zero")
    hist = simulate_equity(_returns(n=500, mu=0.002, sigma=0.005), seed=5, drift="historical")
    assert hist["calibration"]["mu_annual"] > 0.0
    assert cero["calibration"]["mu_annual"] == 0.0
    assert hist["terminal_percentiles"]["p50"] > cero["terminal_percentiles"]["p50"]


def test_deriva_rf_usa_el_tipo_aportado():
    out = simulate_equity(_returns(), seed=5, drift="rf", rf_annual=0.04)
    assert out["calibration"]["mu_annual"] == pytest.approx(math.log1p(0.04), rel=1e-3)
    assert out["rf_annual"] == 0.04


def test_probabilidad_de_ruina_cuenta_el_camino_que_empieza_bajando():
    # Deriva cero: la mitad de los caminos empieza por debajo del NAV inicial;
    # con umbral 0 % todos tienen drawdown <= 0 y prob_bust debe ser 1.
    out = simulate_equity(_returns(mu=0.0, sigma=0.01), seed=11, drift="zero", bust_drawdown=-1e-12)
    assert out["prob_bust"] == 1.0


def test_objetivo_inalcanzable_y_ruina_imposible():
    out = simulate_equity(_returns(), seed=12, goal_multiple=1e6, bust_drawdown=-0.9999)
    assert out["prob_goal"] == 0.0
    assert out["prob_bust"] == 0.0


def test_avisos_y_supuestos_siempre_presentes():
    out = simulate_equity(_returns(), seed=13)
    assert out["warnings"][: len(BASE_WARNINGS)] == BASE_WARNINGS
    assert any("no es una predicción" in w or "no es una prediccion" in w.lower() for w in out["warnings"])
    assert any("Deriva" in a for a in out["assumptions"])


# --------------------------------------------------------------------------
# Defectos de la revisión independiente (2026-12-14)
# --------------------------------------------------------------------------

def test_aportaciones_no_diluyen_el_drawdown_de_inversion():
    # Serie de mercado cayendo: con y sin aportaciones, el drawdown DE
    # INVERSIÓN y prob_bust son idénticos (mismo seed = mismos caminos).
    serie = [-0.10] * 126 + [0.001] * 174
    sin = simulate_equity(serie, seed=21, bust_drawdown=-0.15)
    con = simulate_equity(serie, seed=21, bust_drawdown=-0.15, contribution_amount=2.0, contribution_every=1)
    assert sin["prob_bust"] == 1.0
    assert con["prob_bust"] == 1.0
    assert con["invested_drawdown_percentiles"] == sin["invested_drawdown_percentiles"]
    # El drawdown del patrimonio bruto va aparte, con nombre distinto, y las
    # aportaciones lo diluyen (por eso no se usa para prob_bust).
    assert "wealth_drawdown_percentiles" in con
    assert con["wealth_drawdown_percentiles"]["p50"] > con["invested_drawdown_percentiles"]["p50"]
    assert "wealth_drawdown_percentiles" not in sin


def test_entrada_extrema_es_sin_datos_no_nan():
    # +1000 % diario durante el mínimo de sesiones: fuera de dominio.
    out = simulate_equity([1000.0] * MIN_SESSIONS, seed=1, drift="historical")
    assert out["status"] == "sin datos"
    assert "terminal_percentiles" not in out
    # Y justo en el borde admitido, el resultado nunca es NaN.
    out_ok = simulate_equity([10.0 if i % 2 else -0.9 for i in range(200)], seed=1, drift="historical")
    if out_ok["status"] == "disponible":
        import math as _m
        assert all(_m.isfinite(v) for v in out_ok["terminal_percentiles"].values())


def test_resultado_no_finito_es_sin_datos():
    # Entrada dentro de dominio pero que desborda la exponencial en horizonte largo.
    out = simulate_equity([9.99] * MIN_SESSIONS, seed=1, drift="historical", horizon_days=400)
    assert out["status"] == "sin datos"
    assert "terminal_percentiles" not in out


def test_horizonte_corto_sin_aportaciones_no_rechaza():
    out = simulate_equity(_returns(), seed=1, horizon_days=10, contribution_amount=0.0)
    assert out["status"] == "disponible"
    assert out["total_contributed"] == 0.0


def test_intervalo_de_aportacion_mayor_que_horizonte_no_rechaza():
    out = simulate_equity(_returns(), seed=1, horizon_days=10, contribution_amount=100.0, contribution_every=21)
    assert out["status"] == "disponible"
    assert out["total_contributed"] == 0.0
    assert "wealth_drawdown_percentiles" not in out


def test_calibracion_declara_muestral_no_maxima_verosimilitud():
    out = simulate_equity(_returns(), seed=1)
    assert any("ddof=1" in a for a in out["assumptions"])
