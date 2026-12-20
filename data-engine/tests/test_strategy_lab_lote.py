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
        ({"turnover_fn": 3}, "^turnover_fn debe ser callable o None$"),
        ({"coste_lado": -0.1}, "^coste_lado debe ser un numero finito >= 0$"),
        ({"coste_lado": True}, "^coste_lado debe ser un numero finito >= 0$"),
        ({"coste_lado": float("nan")}, "^coste_lado debe ser un numero finito >= 0$"),
        ({"coste_lado": "x"}, "^coste_lado debe ser un numero finito >= 0$"),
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
                                   "vol_anual": None, "dd_max": None,
                                   "meses_positivos_pct": None, "peor_mes": None, "meses": 0}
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

    def test_trampa_puntual_en_un_corte_de_la_rejilla(self):
        t0 = 693  # 694 es corte de la rejilla (64 + 63*10) y dia de subida: leer t0+1 se delata ahi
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
                                             "bate_benchmark", "avisos", "rotacion_anual", "estabilidad_tramos", "auditoria",
                                             "coste_equilibrio_bp_lado"}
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


def f_trampa_tardia(fechas, precios, tipos, a, b):
    """Causal hasta el dia 400; despues mira el cierre de t+1 (un solo corte central la dejaba pasar)."""
    p = precios["S0"]
    return [p[t] / p[t - 1] - 1 if t < 400 else (0.05 if p[min(t + 1, len(p) - 1)] != p[t] else -0.05)
            for t in range(a, b)]


def f_nan(fechas, precios, tipos, a, b):
    return [float("nan")] * (b - a)


def f_inf(fechas, precios, tipos, a, b):
    return [float("inf")] * (b - a)


class TestCausalidadMulticorte:
    def test_trampa_que_mira_futuro_solo_al_final_es_no_causal(self):
        out = l.run_lote([l.Candidata("trampa400", f_trampa_tardia, warmup=1)], FECHAS, PRECIOS)
        assert out["candidatas"][0]["estado"] == "no_causal"

    def test_cortes_en_rejilla_y_fin_menos_uno(self):
        cortes = l._cortes_causalidad(1, FIN)
        assert cortes == sorted(set(range(64, FIN - 1, 63)) | {FIN - 1})
        assert l._cortes_causalidad(5, 25) == [24]  # tramo corto: solo fin-1
        assert l._cortes_causalidad(1, 127) == [64, 126]  # fin-1 fuera de la rejilla: se anade aparte
        assert l._cortes_causalidad(1, 129) == [64, 127, 128]  # fin-2 en la rejilla y fin-1 aparte
        assert l._cortes_causalidad(5, 7) == []  # tramo de 2: ningun corte comparable (a+1 excluido)
        assert l._cortes_causalidad(5, 8) == [7]

    def test_causalidad_no_reejecuta_la_corrida_completa_por_corte(self):
        # Regresion «motor no responde» sin veredicto: cada corte ejecutaba
        # la candidata dos veces (truncada y completa) mas la corrida real;
        # con el panel real (~4.700 sesiones) el lote pasaba del timeout
        # manual de 55 s. Ahora: corrida real + una truncada por corte.
        llamadas = []

        def f_contando(fechas, precios, tipos, a, b):
            llamadas.append((len(precios["S0"]), a, b))
            p = precios["S0"]
            return [p[t] / p[t - 1] - 1 for t in range(a, b)]

        out = l.run_lote([l.Candidata("ok", f_contando, warmup=1)], FECHAS, PRECIOS)
        assert out["candidatas"][0]["estado"] == "ok"
        cortes = l._cortes_causalidad(1, FIN)
        assert len(llamadas) == 1 + len(cortes)
        assert llamadas[0] == (FIN, 1, FIN)  # la corrida real, primero
        assert [c[0] for c in llamadas[1:]] == cortes  # truncadas, una por corte

    def test_nan_es_retornos_no_validos_no_no_causal(self):
        out = l.run_lote([l.Candidata("nan", f_nan, warmup=1)], FECHAS, PRECIOS)
        assert out["candidatas"][0]["estado"] == "retornos_no_validos"

    def test_inf_es_retornos_no_validos(self):
        out = l.run_lote([l.Candidata("inf", f_inf, warmup=1)], FECHAS, PRECIOS)
        assert out["candidatas"][0]["estado"] == "retornos_no_validos"


def f_error_al_principio_trampa_despues(fechas, precios, tipos, a, b):
    """Falla con paneles de menos de 500 sesiones; con mas, mira t+1 siempre."""
    p = precios["S0"]
    if len(p) < 500:
        raise RuntimeError("panel corto")
    return [0.05 if p[min(t + 1, len(p) - 1)] != p[t] else -0.05 for t in range(a, b)]


def f_corta_al_principio_trampa_despues(fechas, precios, tipos, a, b):
    """Longitud incorrecta con paneles de menos de 500 sesiones; con mas, mira t+1 siempre."""
    p = precios["S0"]
    if len(p) < 500:
        return [0.0] * (b - a - 1)
    return [0.05 if p[min(t + 1, len(p) - 1)] != p[t] else -0.05 for t in range(a, b)]


def f_nan_al_principio_trampa_despues(fechas, precios, tipos, a, b):
    """NaN con paneles de menos de 500 sesiones; con mas, mira t+1 siempre."""
    p = precios["S0"]
    if len(p) < 500:
        return [float("nan")] * (b - a)
    return [0.05 if p[min(t + 1, len(p) - 1)] != p[t] else -0.05 for t in range(a, b)]


def f_corta_solo_truncada(fechas, precios, tipos, a, b):
    """Longitud incorrecta solo en los cortes truncados; en la llamada real (panel completo) es valida:
    la causalidad difiere el veredicto y el estado final es ok."""
    if len(precios["S0"]) < FIN:
        return [0.0] * (b - a - 1)
    return [0.001] * (b - a)


def f_nan_solo_truncada(fechas, precios, tipos, a, b):
    """NaN solo en los cortes truncados; valida en la llamada real: el estado final es ok."""
    if len(precios["S0"]) < FIN:
        return [float("nan")] * (b - a)
    return [0.001] * (b - a)


class TestCausalidadDifiereVeredictos:
    @pytest.mark.parametrize("f", [f_error_al_principio_trampa_despues, f_corta_al_principio_trampa_despues,
                                   f_nan_al_principio_trampa_despues])
    def test_fallo_temprano_no_oculta_trampa_tardia(self, f):
        # Un fallo (error, longitud o NaN) en los primeros cortes NO detiene la prueba: los cortes
        # posteriores pillan la trampa y la etiqueta es no_causal.
        out = l.run_lote([l.Candidata("x", f, warmup=1)], FECHAS, PRECIOS)
        assert out["candidatas"][0]["estado"] == "no_causal"

    @pytest.mark.parametrize("f", [f_corta_solo_truncada, f_nan_solo_truncada])
    def test_inutilizable_solo_en_truncados_difiere_a_la_llamada_real(self, f):
        out = l.run_lote([l.Candidata("x", f, warmup=1)], FECHAS, PRECIOS)
        assert out["candidatas"][0]["estado"] == "ok"


def _lcg(seed_r, n=N):
    out = []
    x = seed_r
    for i in range(n):
        x = (1103515245 * x + 12345) % (2**31)
        out.append((x / 2**31 - 0.5) * 0.02)
    return out


def _f_stream(stream):
    def f(fechas, precios, tipos, a, b):
        return [stream[t] for t in range(a, b)]
    return f


class TestPboSeedSePropaga:
    CANDS = [l.Candidata("a", _f_stream(_lcg(13)), warmup=1),
             l.Candidata("b", _f_stream(_lcg(990)), warmup=100),
             l.Candidata("c", _f_stream(_lcg(1967)), warmup=200)]

    def test_pbo_del_lote_usa_la_seed_pedida(self):
        # Si run_lote dejara de pasar seed=seed a pbo_cscv, el valor con seed=5 seria el de seed=0.
        from app.services.strategy_lab_pbo import pbo_cscv
        fin = FIN
        comun = {cd.nombre: cd.funcion(FECHAS, PRECIOS, None, cd.warmup, fin)[200 - cd.warmup:]
                 for cd in self.CANDS}
        for seed, esperado in ((0, 0.4093333333333333), (5, 0.4003333333333333)):
            out = l.run_lote(self.CANDS, FECHAS, PRECIOS, seed=seed)
            assert out["pbo"]["pbo"] == pytest.approx(esperado)
            assert out["pbo"]["pbo"] == pbo_cscv(comun, seed=seed)["pbo"]


class TestHoldoutParametrico:
    def test_holdout_cambia_fin_exploracion(self):
        c = [l.Candidata("p", f_precio("S0"), warmup=1)]
        assert l.run_lote(c, FECHAS, PRECIOS, holdout=200)["fin_exploracion"] == N - 200
        assert l.run_lote(c, FECHAS, PRECIOS)["fin_exploracion"] == N - 504


def f_const(r):
    def f(fechas, precios, tipos, a, b):
        return [r] * (b - a)
    return f


def t_const(x):
    def tf(fechas, precios, tipos, a, b):
        return x
    return tf


class TestCosteEquilibrioLote:
    """c* = c0 + (ret_i - ret_b) / (T_i - T_b), en pb por lado (lineal en el coste, declarado)."""

    def test_valor_exacto(self):
        cands = [l.Candidata("bench", f_const(0.0002), es_benchmark=True, turnover_fn=t_const(1.0)),
                 l.Candidata("cand", f_const(0.001), turnover_fn=t_const(4.0), coste_lado=0.001)]
        out = l.run_lote(cands, FECHAS, PRECIOS)
        filas = {r["nombre"]: r for r in out["candidatas"]}
        ri, rb = 0.001 * 252, 0.0002 * 252
        esperado = (0.001 + (ri - rb) / (4.0 - 1.0)) * 10000
        assert filas["cand"]["coste_equilibrio_bp_lado"] == pytest.approx(esperado, rel=1e-9)
        assert filas["cand"]["rotacion_anual"] == 4.0
        assert filas["bench"]["rotacion_anual"] == 1.0
        assert filas["bench"]["coste_equilibrio_bp_lado"] is None
        assert filas["cand"]["avisos"] == []

    def test_coste_lado_editable_entra_en_la_formula(self):
        cands = [l.Candidata("bench", f_const(0.0002), es_benchmark=True, turnover_fn=t_const(1.0)),
                 l.Candidata("cand", f_const(0.001), turnover_fn=t_const(4.0), coste_lado=0.002)]
        out = l.run_lote(cands, FECHAS, PRECIOS)
        fila = {r["nombre"]: r for r in out["candidatas"]}["cand"]
        ri, rb = 0.001 * 252, 0.0002 * 252
        assert fila["coste_equilibrio_bp_lado"] == pytest.approx(
            (0.002 + (ri - rb) / 3.0) * 10000, rel=1e-9)

    def test_sin_turnover_declarado(self):
        cands = [l.Candidata("bench", f_const(0.0002), es_benchmark=True, turnover_fn=t_const(1.0)),
                 l.Candidata("cand", f_const(0.001))]
        out = l.run_lote(cands, FECHAS, PRECIOS)
        fila = {r["nombre"]: r for r in out["candidatas"]}["cand"]
        assert fila["rotacion_anual"] is None
        assert fila["coste_equilibrio_bp_lado"] is None
        assert fila["avisos"] == ["Sin rotacion declarada: coste de equilibrio no calculable."]

    def test_rotacion_no_supera_benchmark(self):
        cands = [l.Candidata("bench", f_const(0.0002), es_benchmark=True, turnover_fn=t_const(4.0)),
                 l.Candidata("cand", f_const(0.001), turnover_fn=t_const(4.0))]
        out = l.run_lote(cands, FECHAS, PRECIOS)
        fila = {r["nombre"]: r for r in out["candidatas"]}["cand"]
        assert fila["coste_equilibrio_bp_lado"] is None
        assert fila["avisos"] == [
            "La rotacion no supera a la del benchmark: no hay coste de equilibrio finito."]

    def test_sin_benchmark(self):
        out = l.run_lote([l.Candidata("cand", f_const(0.001), turnover_fn=t_const(4.0))],
                         FECHAS, PRECIOS)
        fila = out["candidatas"][0]
        assert fila["coste_equilibrio_bp_lado"] is None
        assert "Sin benchmark viable: coste de equilibrio no calculable." in fila["avisos"]

    def test_benchmark_sin_rotacion(self):
        cands = [l.Candidata("bench", f_const(0.0002), es_benchmark=True),
                 l.Candidata("cand", f_const(0.001), turnover_fn=t_const(4.0))]
        out = l.run_lote(cands, FECHAS, PRECIOS)
        fila = {r["nombre"]: r for r in out["candidatas"]}["cand"]
        assert fila["coste_equilibrio_bp_lado"] is None
        assert fila["avisos"] == [
            "El benchmark no declara rotacion: coste de equilibrio no calculable."]

    def test_turnover_invalido(self):
        def t_mal(fechas, precios, tipos, a, b):
            return float("nan")
        cands = [l.Candidata("bench", f_const(0.0002), es_benchmark=True, turnover_fn=t_const(1.0)),
                 l.Candidata("cand", f_const(0.001), turnover_fn=t_mal)]
        out = l.run_lote(cands, FECHAS, PRECIOS)
        fila = {r["nombre"]: r for r in out["candidatas"]}["cand"]
        assert fila["rotacion_anual"] is None
        assert fila["coste_equilibrio_bp_lado"] is None
        assert fila["avisos"] == [
            "turnover_fn no devolvio un numero finito >= 0: sin coste de equilibrio.",
            "Sin rotacion declarada: coste de equilibrio no calculable."]


class TestCosteEquilibrioLoteExtra:
    def test_candidata_fronteras_validas(self):
        # coste_lado = 0 es valido (frontera); turnover_fn None es valido.
        l.run_lote([l.Candidata("x", f_precio("S0"), coste_lado=0.0)], FECHAS, PRECIOS)

    def test_turnover_fn_recibe_datos_truncados(self):
        vistos = {}
        def tf(fechas, precios, tipos, a, b):
            vistos.update(n=len(fechas), a=a, b=b,
                          np=len(precios["S0"]), nt=len(tipos["TBILL"]))
            return 4.0
        tipos = {"TBILL": [0.02] * N}
        cands = [l.Candidata("bench", f_const(0.0002), es_benchmark=True, warmup=2,
                             turnover_fn=t_const(1.0)),
                 l.Candidata("cand", f_const(0.001), warmup=7, turnover_fn=tf)]
        l.run_lote(cands, FECHAS, PRECIOS, tipos)
        assert vistos == {"n": FIN, "a": 7, "b": FIN, "np": FIN, "nt": FIN}

    def test_turnover_bool_es_invalido(self):
        def t_bool(fechas, precios, tipos, a, b):
            return True
        cands = [l.Candidata("bench", f_const(0.0002), es_benchmark=True, turnover_fn=t_const(1.0)),
                 l.Candidata("cand", f_const(0.001), turnover_fn=t_bool)]
        out = l.run_lote(cands, FECHAS, PRECIOS)
        fila = {r["nombre"]: r for r in out["candidatas"]}["cand"]
        assert fila["rotacion_anual"] is None
        assert fila["avisos"] == [
            "turnover_fn no devolvio un numero finito >= 0: sin coste de equilibrio.",
            "Sin rotacion declarada: coste de equilibrio no calculable."]

    def test_turnover_cero_es_valido(self):
        cands = [l.Candidata("bench", f_const(0.0002), es_benchmark=True, turnover_fn=t_const(1.0)),
                 l.Candidata("cand", f_const(0.001), turnover_fn=t_const(0.0))]
        out = l.run_lote(cands, FECHAS, PRECIOS)
        fila = {r["nombre"]: r for r in out["candidatas"]}["cand"]
        assert fila["rotacion_anual"] == 0.0
        assert fila["avisos"] == [
            "La rotacion no supera a la del benchmark: no hay coste de equilibrio finito."]

    def test_continue_no_break_con_varias_candidatas(self):
        # La primera candidata no declara rotacion; la segunda aun asi obtiene su c*.
        cands = [l.Candidata("bench", f_const(0.0002), es_benchmark=True, turnover_fn=t_const(1.0)),
                 l.Candidata("cand1", f_const(0.001)),
                 l.Candidata("cand2", f_const(0.001), turnover_fn=t_const(4.0), coste_lado=0.001)]
        out = l.run_lote(cands, FECHAS, PRECIOS)
        filas = {r["nombre"]: r for r in out["candidatas"]}
        assert filas["cand1"]["coste_equilibrio_bp_lado"] is None
        ri, rb = 0.001 * 252, 0.0002 * 252
        assert filas["cand2"]["coste_equilibrio_bp_lado"] == pytest.approx(
            (0.001 + (ri - rb) / 3.0) * 10000, rel=1e-9)

    def test_frontera_rotacion_igual_a_benchmark(self):
        # ti == tb + 1e-12 exactamente: no supera (frontera del <=).
        cands = [l.Candidata("bench", f_const(0.0002), es_benchmark=True, turnover_fn=t_const(4.0)),
                 l.Candidata("cand", f_const(0.001), turnover_fn=t_const(4.0 + 1e-12))]
        out = l.run_lote(cands, FECHAS, PRECIOS)
        fila = {r["nombre"]: r for r in out["candidatas"]}["cand"]
        assert fila["coste_equilibrio_bp_lado"] is None
        assert fila["avisos"] == [
            "La rotacion no supera a la del benchmark: no hay coste de equilibrio finito."]

    def test_rotacion_apenas_superior_da_valor(self):
        # ti = tb + 0,5: supera con claridad; se calcula c*.
        cands = [l.Candidata("bench", f_const(0.0002), es_benchmark=True, turnover_fn=t_const(4.0)),
                 l.Candidata("cand", f_const(0.001), turnover_fn=t_const(4.5), coste_lado=0.001)]
        out = l.run_lote(cands, FECHAS, PRECIOS)
        fila = {r["nombre"]: r for r in out["candidatas"]}["cand"]
        ri, rb = 0.001 * 252, 0.0002 * 252
        assert fila["coste_equilibrio_bp_lado"] == pytest.approx(
            (0.001 + (ri - rb) / 0.5) * 10000, rel=1e-9)

    def test_claves_exactas_con_turnover(self):
        # Las claves privadas no se filtran al resultado.
        out = l.run_lote([l.Candidata("bench", f_const(0.0002), es_benchmark=True,
                                      turnover_fn=t_const(1.0)),
                          l.Candidata("cand", f_const(0.001), turnover_fn=t_const(4.0))],
                         FECHAS, PRECIOS)
        for fila in out["candidatas"]:
            assert set(fila) == {"nombre", "es_benchmark", "n_pruebas", "warmup", "estado",
                                 "metricas", "dsr", "delta_sharpe_vs_benchmark",
                                 "bate_benchmark", "avisos", "rotacion_anual", "estabilidad_tramos", "auditoria",
                                 "coste_equilibrio_bp_lado"}


    def test_benchmark_sin_rotacion_con_varias_candidatas(self):
        # continue (no break): ambas candidatas reciben el aviso.
        cands = [l.Candidata("bench", f_const(0.0002), es_benchmark=True),
                 l.Candidata("cand1", f_const(0.001), turnover_fn=t_const(4.0)),
                 l.Candidata("cand2", f_const(0.002), turnover_fn=t_const(4.0))]
        out = l.run_lote(cands, FECHAS, PRECIOS)
        filas = {r["nombre"]: r for r in out["candidatas"]}
        for nombre in ("cand1", "cand2"):
            assert filas[nombre]["avisos"] == [
                "El benchmark no declara rotacion: coste de equilibrio no calculable."]

    def test_rotacion_no_supera_con_varias_candidatas(self):
        # continue (no break): cand1 cae en la frontera y cand2 aun obtiene su c*.
        cands = [l.Candidata("bench", f_const(0.0002), es_benchmark=True, turnover_fn=t_const(4.0)),
                 l.Candidata("cand1", f_const(0.001), turnover_fn=t_const(4.0)),
                 l.Candidata("cand2", f_const(0.001), turnover_fn=t_const(8.0), coste_lado=0.001)]
        out = l.run_lote(cands, FECHAS, PRECIOS)
        filas = {r["nombre"]: r for r in out["candidatas"]}
        assert filas["cand1"]["avisos"] == [
            "La rotacion no supera a la del benchmark: no hay coste de equilibrio finito."]
        ri, rb = 0.001 * 252, 0.0002 * 252
        assert filas["cand2"]["coste_equilibrio_bp_lado"] == pytest.approx(
            (0.001 + (ri - rb) / 4.0) * 10000, rel=1e-9)
