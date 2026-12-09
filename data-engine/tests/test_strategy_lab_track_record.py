"""Track record bruto/neto lado a lado: solo reordena lo que midio el motor."""
from __future__ import annotations

import math
from datetime import date, timedelta

import pytest

from app.services import strategy_lab_engine as eng
from app.services import strategy_lab_track_record as tr

D0 = date(2020, 1, 6)


def _dias(n):
    out, d = [], D0
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def _px(n=600):
    fechas = _dias(n)
    a = [100 * (1 + 0.0004 * i + 0.02 * math.sin(i / 9)) for i in range(n)]
    b = [100 * (1 + 0.0002 * i + 0.03 * math.cos(i / 11)) for i in range(n)]
    return {"A": list(zip(fechas, a, strict=True)), "B": list(zip(fechas, b, strict=True))}


def _res(**over):
    base = {
        "plantilla": "rebalance", "inicio": "2020-02-03", "fin": "2022-04-01",
        "supuestos": {"comision_bps": 5.0, "slippage_bps": 5.0},
        "bruto": {"retorno_total": 0.30, "cagr": 0.12, "volatilidad_anual": 0.15, "sharpe_anual": 0.8,
                  "max_drawdown": -0.20},
        "neto": {"retorno_total": 0.25, "cagr": 0.10, "volatilidad_anual": 0.15, "sharpe_anual": 0.7,
                 "max_drawdown": -0.21},
        "benchmark": {"retorno_total": 0.20, "cagr": 0.08, "volatilidad_anual": 0.18, "sharpe_anual": 0.5,
                      "max_drawdown": -0.30},
        "coste_equilibrio_bp_lado": 30.0, "rotacion_anual": 4.0, "costes_totales": 0.05, "operaciones": 12,
        "avisos": ["aviso del motor"],
    }
    base.update(over)
    return base


class TestFilas:
    def test_cinco_metricas_en_orden_con_diferencia_neto_menos_bruto(self):
        out = tr.comparar_bruto_neto(_res())
        assert out["estado"] == "ok"
        assert [f["clave"] for f in out["filas"]] == ["retorno_total", "cagr", "volatilidad_anual", "sharpe_anual",
                                                      "max_drawdown"]
        cagr = out["filas"][1]
        assert cagr["etiqueta"] == "Retorno anual compuesto" and cagr["unidad"] == "pct"
        assert cagr["bruto"] == 0.12 and cagr["neto"] == 0.10 and cagr["benchmark"] == 0.08
        assert cagr["diferencia"] == pytest.approx(-0.02)
        assert out["filas"][3]["unidad"] == "ratio"
        assert (out["plantilla"], out["inicio"], out["fin"]) == ("rebalance", "2020-02-03", "2022-04-01")

    def test_valor_no_numerico_o_no_finito_sale_none(self):
        bruto = {"cagr": float("nan"), "retorno_total": True, "sharpe_anual": "x", "volatilidad_anual": None}
        out = tr.comparar_bruto_neto(_res(bruto=bruto))
        for fila in out["filas"][:4]:
            assert fila["bruto"] is None and fila["diferencia"] is None
        assert out["filas"][4]["bruto"] is None  # clave ausente
        assert out["filas"][0]["neto"] == 0.25

    def test_enteros_se_convierten_a_float(self):
        out = tr.comparar_bruto_neto(_res(neto={"retorno_total": 1}))
        assert out["filas"][0]["neto"] == 1.0 and isinstance(out["filas"][0]["neto"], float)

    def test_sin_benchmark(self):
        out = tr.comparar_bruto_neto(_res(benchmark=None))
        assert all(f["benchmark"] is None for f in out["filas"])


class TestCostes:
    def test_margen_positivo_si_el_supuesto_esta_por_debajo_del_equilibrio(self):
        c = tr.comparar_bruto_neto(_res())["costes"]
        assert c == {"coste_lado_bp": 10.0, "coste_equilibrio_bp_lado": 30.0, "margen_bp_lado": 20.0,
                     "rotacion_anual": 4.0, "costes_totales": 0.05, "operaciones": 12}

    def test_margen_negativo_si_el_supuesto_supera_al_equilibrio(self):
        c = tr.comparar_bruto_neto(_res(coste_equilibrio_bp_lado=4.0))["costes"]
        assert c["margen_bp_lado"] == -6.0

    def test_sin_equilibrio_avisa_y_margen_none(self):
        out = tr.comparar_bruto_neto(_res(coste_equilibrio_bp_lado=None))
        assert out["costes"]["margen_bp_lado"] is None
        assert "Coste de equilibrio no definido para esta corrida." in out["avisos"]

    def test_con_equilibrio_no_avisa_de_que_falta(self):
        assert "Coste de equilibrio no definido para esta corrida." not in tr.comparar_bruto_neto(_res())["avisos"]

    def test_sin_supuestos_no_hay_coste_lado_ni_aviso_de_supuesto(self):
        out = tr.comparar_bruto_neto(_res(supuestos={}))
        assert out["costes"]["coste_lado_bp"] is None and out["costes"]["margen_bp_lado"] is None
        assert tr.AVISO_SUPUESTO not in out["avisos"]
        out2 = tr.comparar_bruto_neto(_res(supuestos={"comision_bps": 5.0}))
        assert out2["costes"]["coste_lado_bp"] is None

    def test_costes_editables_se_suman(self):
        out = tr.comparar_bruto_neto(_res(supuestos={"comision_bps": 2.0, "slippage_bps": 3.5}))
        assert out["costes"]["coste_lado_bp"] == 5.5 and out["costes"]["margen_bp_lado"] == 24.5


class TestAvisos:
    def test_orden_y_etiquetas_no_medido(self):
        out = tr.comparar_bruto_neto(_res())
        assert out["avisos"] == ["aviso del motor", tr.NO_MEDIDO_IGUAL_RIESGO, tr.AVISO_SUPUESTO,
                                 tr.NO_MEDIDO_SUPERVIVENCIA]
        assert "NO_MEDIDO" in tr.NO_MEDIDO_IGUAL_RIESGO and "NO_MEDIDO" in tr.NO_MEDIDO_SUPERVIVENCIA
        assert out["benchmark_igual_riesgo"] is None

    def test_benchmark_igual_riesgo_medido_quita_el_aviso(self):
        igual = {"cagr": 0.07, "sharpe_anual": 0.4, "retorno_total": 0.15, "volatilidad_anual": 0.15,
                 "max_drawdown": -0.25, "extra": 9}
        out = tr.comparar_bruto_neto(_res(), benchmark_igual_riesgo=igual)
        assert out["benchmark_igual_riesgo"] == {"retorno_total": 0.15, "cagr": 0.07, "volatilidad_anual": 0.15,
                                                 "sharpe_anual": 0.4, "max_drawdown": -0.25}
        assert tr.NO_MEDIDO_IGUAL_RIESGO not in out["avisos"]

    def test_no_muta_la_entrada(self):
        r = _res()
        tr.comparar_bruto_neto(r)
        assert r["avisos"] == ["aviso del motor"]

    def test_sin_avisos_en_el_resultado(self):
        r = _res()
        del r["avisos"]
        assert tr.comparar_bruto_neto(r)["avisos"][0] == tr.NO_MEDIDO_IGUAL_RIESGO


class TestSinDatos:
    @pytest.mark.parametrize("falta", ["bruto", "neto"])
    def test_sin_bruto_o_neto(self, falta):
        out = tr.comparar_bruto_neto(_res(**{falta: None}))
        assert out["estado"] == "sin_datos"
        assert "Sin resultado bruto y neto: no hay comparación que mostrar." in out["avisos"]

    def test_resultado_vacio_del_motor(self):
        out = tr.comparar_bruto_neto(eng._empty("rebalance", {}, eng.CostAssumptions(), ["x"]))
        assert out["estado"] == "sin_datos" and out["costes"]["rotacion_anual"] is None
        assert all(f["bruto"] is None for f in out["filas"])


class TestConMotorReal:
    def test_neto_no_supera_al_bruto_y_cuadra_con_el_motor(self):
        px = _px()
        res = eng.run_strategy("rebalance", {"frequency": "mensual"}, px, px["A"])
        out = tr.comparar_bruto_neto(res)
        assert out["estado"] == "ok"
        fila = next(f for f in out["filas"] if f["clave"] == "cagr")
        assert fila["bruto"] == res["bruto"]["cagr"] and fila["neto"] == res["neto"]["cagr"]
        assert fila["neto"] <= fila["bruto"]
        assert out["costes"]["coste_lado_bp"] == 10.0
        assert out["costes"]["rotacion_anual"] == res["rotacion_anual"]


class TestVeracidadDelBenchmark:
    def test_el_aviso_no_afirma_que_benchmark_es_la_tabla(self):
        # La serie del benchmark es libre: el texto no puede nombrar cual es ni decir como se calcula.
        assert "mantener" not in tr.NO_MEDIDO_IGUAL_RIESGO and "mantenido" not in tr.NO_MEDIDO_IGUAL_RIESGO
        assert tr.NO_MEDIDO_IGUAL_RIESGO.startswith("Benchmark SPY a igual riesgo: NO_MEDIDO")
        assert "no está ajustado por riesgo" in tr.NO_MEDIDO_IGUAL_RIESGO
