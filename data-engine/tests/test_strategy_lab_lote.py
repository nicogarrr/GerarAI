"""Orquestador del lote: causalidad por truncado, contador unico, PBO, DSR y holdout intacto.

Series sinteticas construidas desde retornos alternos exactos; sin BD ni datos reales.
"""
from __future__ import annotations

import math

import pytest

from app.services import strategy_lab_lote as l

TR = 252
N = 2000  # fin = 1496 con holdout 504


def panel_desde_retornos(*series):
    """Precios encadenados a partir de retornos diarios; varias series alternadas entre si."""
    precios = {}
    for k, rets in enumerate(series):
        p = [100.0]
        for r in rets:
            p.append(p[-1] * (1 + r))
        precios[f"S{k}"] = p[1:]
    return list(range(N)), precios


def pat(a, b, n):
    return [a if i % 2 == 0 else b for i in range(n)]


def f_precio(sym):
    def f(fechas, precios, tipos, a, b):
        p = precios[sym]
        return [p[t] / p[t - 1] - 1 for t in range(a, b)]
    return f


def f_trampa(fechas, precios, tipos, a, b):
    p = precios["S0"]
    return [0.01 if p[min(t + 1, len(p) - 1)] > p[t] else -0.01 for t in range(a, b)]


def f_error(fechas, precios, tipos, a, b):
    raise RuntimeError("fallo de la candidata")


def f_mal_len(fechas, precios, tipos, a, b):
    return [0.001]


FECHAS, PRECIOS = panel_desde_retornos(pat(0.03, -0.01, N), pat(0.01, -0.005, N))
FIN = N - 504


class TestValidacion:
    @pytest.mark.parametrize("cands,msg", [
        ([], "^El lote necesita al menos una candidata$"),
        ([l.Candidata("x", f_precio("S0")), l.Candidata("x", f_precio("S0"))], "^nombres de candidata duplicados$"),
        ([l.Candidata("a", f_precio("S0"), es_benchmark=True),
          l.Candidata("b", f_precio("S0"), es_benchmark=True)], "^a lo sumo una candidata puede ser benchmark$"),
    ])
    def test_lote(self, cands, msg):
        with pytest.raises(ValueError, match=msg):
            l.run_lote(cands, FECHAS, PRECIOS)

    @pytest.mark.parametrize("kw,msg", [
        ({"nombre": ""}, "^nombre no puede estar vacio$"),
        ({"nombre": 7}, "^nombre no puede estar vacio$"),
        ({"funcion": None}, "^funcion debe ser callable$"),
        ({"n_pruebas": 0}, "^n_pruebas debe ser un entero >= 1$"), ({"n_pruebas": 1.5}, "^n_pruebas debe ser un entero >= 1$"), ({"n_pruebas": True}, "^n_pruebas debe ser un entero >= 1$"),
        ({"warmup": -1}, "^warmup debe ser un entero >= 0$"), ({"warmup": 0.5}, "^warmup debe ser un entero >= 0$"), ({"warmup": True}, "^warmup debe ser un entero >= 0$"),
    ])
    def test_candidata(self, kw, msg):
        args = {"nombre": "x", "funcion": f_precio("S0"), **kw}
        with pytest.raises(ValueError, match=msg):
            l.run_lote([l.Candidata(**args)], FECHAS, PRECIOS)

    def test_panel(self):
        c = [l.Candidata("x", f_precio("S0"))]
        with pytest.raises(ValueError, match="^fechas no puede estar vacio$"):
            l.run_lote(c, [], PRECIOS)
        with pytest.raises(ValueError, match="^precios no puede estar vacio$"):
            l.run_lote(c, FECHAS, {})
        with pytest.raises(ValueError, match=r"^precios\[S0\] debe tener una entrada finita y positiva por fecha$"):
            l.run_lote(c, FECHAS, {"S0": PRECIOS["S0"][:-1]})
        with pytest.raises(ValueError, match=r"^precios\[S0\] debe tener una entrada finita y positiva por fecha$"):
            l.run_lote(c, FECHAS, {"S0": [0.0] * N})
        with pytest.raises(ValueError, match=r"^tipos\[TB\] debe tener una entrada finita por fecha$"):
            l.run_lote(c, FECHAS, PRECIOS, {"TB": [0.01] * (N - 1)})
        with pytest.raises(ValueError, match=r"^tipos\[TB\] debe tener una entrada finita por fecha$"):
            l.run_lote(c, FECHAS, PRECIOS, {"TB": [0.01] * (N - 1) + [math.nan]})

    def test_holdout_mayor_que_el_panel(self):
        with pytest.raises(ValueError, match="^El holdout debe tener al menos 1 sesion"):
            l.run_lote([l.Candidata("x", f_precio("S0"))], FECHAS[:300], {"S0": PRECIOS["S0"][:300]})

    def test_panel_de_una_fecha(self):
        with pytest.raises(ValueError, match="^El holdout debe tener al menos 1 sesion"):
            l.run_lote([l.Candidata("x", f_precio("S0"))], FECHAS[:1], {"S0": PRECIOS["S0"][:1]})


class TestRunLote:
    def test_metricas_exactas_y_contador(self):
        out = l.run_lote([l.Candidata("mom", f_precio("S0"), n_pruebas=7, warmup=2)], FECHAS, PRECIOS)
        assert out["metodo"] == "lote_v1" and out["estado"] == "ok"
        assert out["n_sesiones"] == N and out["fin_exploracion"] == FIN
        assert out["contador_total"] == 7
        row = out["candidatas"][0]
        assert row["estado"] == "ok"
        m = row["metricas"]
        assert m["n"] == FIN - 2
        assert m["sharpe"] == pytest.approx(0.01 / 0.02 * math.sqrt(TR))
        assert m["retorno_anual_aritmetico"] == pytest.approx(0.01 * TR)
        assert m["vol_anual"] == pytest.approx(0.02 * math.sqrt(TR))
        assert m["dd_max"] < 0
        assert row["dsr"]["n_trials"] == 7
        assert "_rets" not in row

    def test_contador_suma_todo_incluidas_las_fallidas(self):
        out = l.run_lote([
            l.Candidata("corta", f_precio("S0"), n_pruebas=11, warmup=FIN - 5),
            l.Candidata("ok", f_precio("S0"), n_pruebas=3, warmup=1),
            l.Candidata("trampa", f_trampa, n_pruebas=5),
            l.Candidata("rota", f_error, n_pruebas=2),
            l.Candidata("final", f_precio("S1"), n_pruebas=1, warmup=1),
        ], FECHAS, PRECIOS)
        assert out["contador_total"] == 22
        estados = {r["nombre"]: r["estado"] for r in out["candidatas"]}
        assert estados == {"ok": "ok", "trampa": "no_causal", "rota": "error", "corta": "muestra_insuficiente",
                           "final": "ok"}
        assert out["candidatas"][-1]["metricas"] is not None
        assert out["pbo"] is not None and out["pbo"]["n_estrategias"] == 2

    def test_trampa_marcada_y_avisada(self):
        out = l.run_lote([l.Candidata("trampa", f_trampa)], FECHAS, PRECIOS)
        row = out["candidatas"][0]
        assert row["estado"] == "no_causal"
        assert any("datos futuros" in a for a in row["avisos"])

    def test_retornos_no_validos(self):
        out = l.run_lote([l.Candidata("mal", f_mal_len),
                          l.Candidata("sana", f_precio("S0"), warmup=1)], FECHAS, PRECIOS)
        assert out["candidatas"][0]["estado"] == "retornos_no_validos"
        assert out["candidatas"][1]["metricas"] is not None

    def test_delta_vs_benchmark_exacto(self):
        out = l.run_lote([
            l.Candidata("spy10", f_precio("S1"), warmup=2, es_benchmark=True),
            l.Candidata("mom", f_precio("S0"), warmup=2),
        ], FECHAS, PRECIOS)
        bench, row = out["candidatas"]
        esperado = (0.01 / 0.02 - 0.0025 / 0.0075) * math.sqrt(TR)
        assert row["delta_sharpe_vs_benchmark"] == pytest.approx(esperado)
        assert row["bate_benchmark"] is True
        assert bench["delta_sharpe_vs_benchmark"] is None and bench["bate_benchmark"] is None

    def test_sin_benchmark_avisa(self):
        out = l.run_lote([l.Candidata("mom", f_precio("S0"), warmup=1)], FECHAS, PRECIOS)
        assert any(a == "Sin benchmark: anade SPY escalado a la misma vol como candidata es_benchmark."
                   for a in out["avisos"])
        assert any(a == "PBO no calculable: hacen falta al menos 2 candidatas viables en el tramo comun."
                   for a in out["avisos"])

    def test_pbo_con_dos_viables(self):
        out = l.run_lote([l.Candidata("a", f_precio("S0"), warmup=1),
                          l.Candidata("b", f_precio("S1"), warmup=1)], FECHAS, PRECIOS)
        assert out["pbo"] is not None
        assert out["pbo"]["n_estrategias"] == 2

    def test_holdout_intacto(self):
        visto = []

        def espia(fechas, precios, tipos, a, b):
            visto.append((len(fechas), b))
            return [0.001 * (1 if t % 2 == 0 else -1) for t in range(a, b)]
        l.run_lote([l.Candidata("espia", espia)], FECHAS, PRECIOS)
        assert max(b for _, b in visto) <= FIN
        assert max(largo for largo, _ in visto) <= FIN

    def test_sharpe_none_dsr_muestra_insuficiente(self):
        def plana(fechas, precios, tipos, a, b):
            return [0.001] * (b - a)
        out = l.run_lote([l.Candidata("plana", plana)], FECHAS, PRECIOS)
        row = out["candidatas"][0]
        assert row["metricas"]["sharpe"] is None
        assert row["dsr"]["estado"] == "muestra_insuficiente"


class TestEvaluarHoldout:
    def test_metricas_en_el_tramo_final(self):
        out = l.evaluar_holdout(l.Candidata("mom", f_precio("S0")), FECHAS, PRECIOS)
        assert out["estado"] == "ok"
        assert out["metricas"]["n"] == 504
        assert out["metricas"]["sharpe"] == pytest.approx(0.01 / 0.02 * math.sqrt(TR))
        assert any("una sola vez" in a for a in out["avisos"])

    def test_muestra_insuficiente(self):
        out = l.evaluar_holdout(l.Candidata("mom", f_precio("S0")), FECHAS, PRECIOS, holdout=10)
        assert out["estado"] == "muestra_insuficiente"

    def test_retornos_no_validos(self):
        out = l.evaluar_holdout(l.Candidata("mal", f_mal_len), FECHAS, PRECIOS)
        assert out["estado"] == "retornos_no_validos"


def trampa_en(t0):
    def f(fechas, precios, tipos, a, b):
        p = precios["S0"]
        return [0.05 if (t == t0 and p[min(t + 1, len(p) - 1)] > p[t])
                else 0.001 * (1 if t % 2 == 0 else -1) for t in range(a, b)]
    return f


class TestMetricasInternas:
    def test_metricas_vacia_y_corta(self):
        assert l._metricas([]) == {"n": 0, "sharpe": None, "retorno_anual_aritmetico": None,
                                   "vol_anual": None, "dd_max": None}
        m1 = l._metricas([0.01])
        assert m1["n"] == 1 and m1["vol_anual"] is None
        assert m1["retorno_anual_aritmetico"] == pytest.approx(0.01 * TR) and m1["dd_max"] == 0.0
        assert l._metricas([0.01, -0.01])["vol_anual"] is not None

    def test_max_dd_exacto(self):
        assert l._max_dd([0.1, -0.2, 0.05]) == pytest.approx(-0.2)
        assert l._max_dd([0.01, 0.01]) == 0.0

    def test_sr_diario(self):
        assert l._sr_diario([0.001] * 10) is None
        assert l._sr_diario([1e-12, -1e-12] * 10) is None  # frontera exacta
        assert l._sr_diario([2e-12, -2e-12] * 10) == pytest.approx(0.0)
        assert l._sr_diario([0.02, -0.01] * 10) == pytest.approx(0.005 / 0.015)


class TestFronterasYContrato:
    def test_precio_entre_0_y_1_aceptado(self):
        f, p = panel_desde_retornos(pat(0.001, -0.001, N))
        p = {"S0": [x / 1000 for x in p["S0"]]}
        out = l.run_lote([l.Candidata("x", f_precio("S0"), warmup=1)], f, p)
        assert out["candidatas"][0]["estado"] == "ok"

    def test_muestra_insuficiente_frontera_20(self):
        out = l.run_lote([l.Candidata("x", f_precio("S0"), warmup=FIN - 20)], FECHAS, PRECIOS)
        row = out["candidatas"][0]
        assert row["estado"] == "ok" and row["metricas"]["n"] == 20

    def test_holdout_frontera_20(self):
        out = l.evaluar_holdout(l.Candidata("x", f_precio("S0")), FECHAS, PRECIOS, holdout=20)
        assert out["estado"] == "ok" and out["metricas"]["n"] == 20

    def test_fechas_y_tipos_llegan_a_la_candidata(self):
        visto = []

        def f_tasa(fechas, precios, tipos, a, b):
            visto.append((fechas is None, tipos is None))
            return [tipos["TB"][t] / 252 if fechas[t] >= 0 else -0.01 for t in range(a, b)]
        tipos = {"TB": [0.02] * N}
        out = l.run_lote([l.Candidata("tasa", f_tasa)], FECHAS, PRECIOS, tipos)
        assert visto and not any(f_none or t_none for f_none, t_none in visto)
        assert out["candidatas"][0]["metricas"]["retorno_anual_aritmetico"] == pytest.approx(0.02)
        h = l.evaluar_holdout(l.Candidata("tasa", f_tasa), FECHAS, PRECIOS, tipos)
        assert h["metricas"]["retorno_anual_aritmetico"] == pytest.approx(0.02)

    def test_trampa_puntual_en_el_corte(self):
        t0 = 1 + (FIN - 1) // 2 - 1  # 747: solo ahi lee el futuro (impar, p[t0+1] > p[t0])
        out = l.run_lote([l.Candidata("trampa", trampa_en(t0), warmup=1)], FECHAS, PRECIOS)
        assert out["candidatas"][0]["estado"] == "no_causal"

    def test_trampa_aviso_exacto(self):
        out = l.run_lote([l.Candidata("trampa", f_trampa)], FECHAS, PRECIOS)
        assert out["candidatas"][0]["avisos"] == [
            "Cambia sus retornos al ver datos futuros: descartada; sus pruebas cuentan."]

    def test_error_reporta_tipo_y_mensaje(self):
        out = l.run_lote([l.Candidata("rota", f_error)], FECHAS, PRECIOS)
        assert out["candidatas"][0]["avisos"] == ["RuntimeError: fallo de la candidata"]

    def test_bate_benchmark_empate(self):
        out = l.run_lote([l.Candidata("bench", f_precio("S0"), warmup=1, es_benchmark=True),
                          l.Candidata("igual", f_precio("S0"), warmup=1)], FECHAS, PRECIOS)
        row = out["candidatas"][1]
        assert row["delta_sharpe_vs_benchmark"] == pytest.approx(0.0)
        assert row["bate_benchmark"] is False

    def test_sharpe_none_con_benchmark(self):
        def plana(fechas, precios, tipos, a, b):
            return [0.001] * (b - a)
        out = l.run_lote([l.Candidata("bench", f_precio("S0"), warmup=1, es_benchmark=True),
                          l.Candidata("plana", plana)], FECHAS, PRECIOS)
        row = out["candidatas"][1]
        assert row["delta_sharpe_vs_benchmark"] is None and row["bate_benchmark"] is None

    def test_claves_y_avisos_exactos(self):
        out = l.run_lote([l.Candidata("mom", f_precio("S0"), warmup=1)], FECHAS, PRECIOS)
        assert set(out) == {"metodo", "estado", "n_sesiones", "fin_exploracion", "contador_total",
                            "candidatas", "pbo", "avisos"}
        assert set(out["candidatas"][0]) == {"nombre", "es_benchmark", "n_pruebas", "warmup", "estado",
                                             "metricas", "dsr", "delta_sharpe_vs_benchmark",
                                             "bate_benchmark", "avisos"}
        assert out["avisos"][0] == "Resultado historico: no es una prediccion ni un consejo de inversion."
        h = l.evaluar_holdout(l.Candidata("mom", f_precio("S0")), FECHAS, PRECIOS)
        assert set(h) == {"metodo", "estado", "nombre", "metricas", "avisos"}
        assert h["metodo"] == "holdout_final_v1"
        assert h["avisos"][0].startswith("Paso final")
        assert h["avisos"][1] == "Resultado historico: no es una prediccion ni un consejo de inversion."
        with pytest.raises(ValueError, match=r"^tipos\[TB\]"):
            l.evaluar_holdout(l.Candidata("x", f_precio("S0")), FECHAS, PRECIOS, {"TB": [0.01] * 7})

    def test_pbo_excluye_benchmark_y_seed_determinista(self):
        cands = [l.Candidata("bench", f_precio("S1"), warmup=1, es_benchmark=True),
                 l.Candidata("a", f_precio("S0"), warmup=1),
                 l.Candidata("b", f_precio("S1"), warmup=1)]
        out = l.run_lote(cands, FECHAS, PRECIOS)
        assert out["pbo"] is not None and out["pbo"]["n_estrategias"] == 2
        assert out["pbo"]["muestreado"] is True
        assert out["pbo"] == l.run_lote(cands, FECHAS, PRECIOS, seed=0)["pbo"]

    def test_warmups_distintos_alinean(self):
        out = l.run_lote([l.Candidata("a", f_precio("S0"), warmup=1),
                          l.Candidata("b", f_precio("S1"), warmup=2)], FECHAS, PRECIOS)
        assert out["pbo"]["n_estrategias"] == 2

    def test_dsr_con_pool_de_dos(self):
        out = l.run_lote([l.Candidata("a", f_precio("S0"), warmup=1),
                          l.Candidata("b", f_precio("S1"), warmup=1)], FECHAS, PRECIOS)
        for row in out["candidatas"]:
            assert row["dsr"]["dsr"] is not None and row["dsr"]["n_trials"] == 2
