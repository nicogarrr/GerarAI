"""Fronteras de la curva paper y de los objetivos FIRE/rebalanceo."""

from __future__ import annotations

from datetime import date

import pytest

from app.services.curva_paper_fire import (
    PuntoCurva,
    anos_para_fire,
    curva_enabled,
    curva_paper,
    fire_enabled,
    numero_fire,
    progreso_fire,
    rebalanceo,
)


def test_flags_apagados_por_defecto(monkeypatch):
    monkeypatch.delenv("CURVA_PAPER_ENABLED", raising=False)
    monkeypatch.delenv("OBJETIVOS_FIRE_ENABLED", raising=False)
    assert curva_enabled() is False and fire_enabled() is False


def test_curva_vacia_y_un_punto():
    assert curva_paper([])["rentabilidad_total_pct"] is None
    un_punto = curva_paper([PuntoCurva(date(2026, 1, 1), 1000)])
    assert un_punto["rentabilidad_total_pct"] == 0.0
    assert un_punto["mejor_dia_pct"] is None


def test_aportar_no_es_ganar():
    curva = curva_paper(
        [
            PuntoCurva(date(2026, 1, 1), 1000),
            PuntoCurva(date(2026, 1, 2), 2100, flujo_externo=1000),  # +10 % real
            PuntoCurva(date(2026, 1, 3), 1890),  # -10 %
        ]
    )
    assert curva["rentabilidad_total_pct"] == pytest.approx(-1.0)
    assert curva["max_caida_pct"] == pytest.approx(-10.0)
    assert curva["mejor_dia_pct"] == pytest.approx(10.0)
    assert curva["peor_dia_pct"] == pytest.approx(-10.0)


def test_curva_rechaza_imposibles():
    with pytest.raises(ValueError):
        curva_paper([PuntoCurva(date(2026, 1, 1), 0)])
    with pytest.raises(ValueError):
        curva_paper([PuntoCurva(date(2026, 1, 1), 100), PuntoCurva(date(2026, 1, 1), 110)])


def test_numero_y_progreso_fire():
    assert numero_fire(24000) == 600000
    with pytest.raises(ValueError):
        numero_fire(0)
    with pytest.raises(ValueError):
        numero_fire(24000, tasa_retirada=0)
    with pytest.raises(ValueError):
        numero_fire(24000, tasa_retirada=0.5)
    progreso = progreso_fire(750000, 600000)
    assert progreso["alcanzado"] is True
    assert progreso["pct_para_barra"] == 100.0
    assert progreso_fire(-100, 600000)["pct_para_barra"] == 0.0


def test_anos_para_fire():
    assert anos_para_fire(600000, 600000, aportacion_anual=0, rentabilidad_anual=0) == 0
    assert anos_para_fire(0, 1000, aportacion_anual=500, rentabilidad_anual=0) == 2
    assert anos_para_fire(0, 1000, aportacion_anual=0, rentabilidad_anual=0) is None
    with pytest.raises(ValueError):
        anos_para_fire(0, 1000, aportacion_anual=-1, rentabilidad_anual=0)


def test_rebalanceo_bandas():
    resultado = rebalanceo({"RV": 800, "RF": 200}, {"RV": 0.6, "RF": 0.4}, banda_pp=5)
    assert resultado["necesita_rebalanceo"] is True
    filas = {f["activo"]: f for f in resultado["filas"]}
    assert filas["RV"]["ajuste_sugerido"] == pytest.approx(-200)
    assert filas["RF"]["ajuste_sugerido"] == pytest.approx(200)
    dentro = rebalanceo({"RV": 620, "RF": 380}, {"RV": 0.6, "RF": 0.4}, banda_pp=5)
    assert dentro["necesita_rebalanceo"] is False
    assert all(f["ajuste_sugerido"] == 0 for f in dentro["filas"])


def test_rebalanceo_activo_sin_objetivo_y_pesos_invalidos():
    resultado = rebalanceo({"RV": 500, "CRIPTO": 500}, {"RV": 1.0}, banda_pp=5)
    filas = {f["activo"]: f for f in resultado["filas"]}
    assert filas["CRIPTO"]["peso_objetivo_pct"] == 0.0
    assert filas["CRIPTO"]["fuera_de_banda"] is True
    with pytest.raises(ValueError):
        rebalanceo({"RV": 500}, {"RV": 0.5})
    with pytest.raises(ValueError):
        rebalanceo({"RV": -1}, {"RV": 1.0})
    with pytest.raises(ValueError):
        rebalanceo({}, {"RV": 1.0})
