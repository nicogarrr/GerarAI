"""Motor de backtest: costes, ejecucion t+1, ausencia de lookahead y metricas.

Series sinteticas con resultado calculado a mano. No se prueba con datos de
produccion (no medido) ni el rendimiento con universos grandes.
"""

from __future__ import annotations

import json
import math
from datetime import date, timedelta

import pytest

from app.services import strategy_lab_engine as eng
from app.services.strategy_lab_engine import CostAssumptions

D0 = date(2024, 1, 29)  # lunes


def days(n, start=D0):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def series(values, start=D0):
    return list(zip(days(len(values), start), values, strict=True))


class TestCostAssumptions:
    def test_valores_por_defecto_y_version(self):
        c = CostAssumptions()
        assert (c.commission_bps, c.slippage_bps) == (5.0, 5.0)
        assert c.rate == pytest.approx(0.001)
        assert c.version == "supuesto-v1|comision_bps=5|slippage_bps=5"

    @pytest.mark.parametrize("bad", [-1, 1001, float("nan"), float("inf"), "5", None, True])
    def test_rechaza_valores_invalidos(self, bad):
        with pytest.raises(ValueError, match="puntos básicos"):
            CostAssumptions(commission_bps=bad)
        with pytest.raises(ValueError):
            CostAssumptions(slippage_bps=bad)

    def test_acepta_fronteras(self):
        assert CostAssumptions(0, 1000).rate == pytest.approx(0.1)


class TestMatrix:
    def test_union_de_fechas_y_precios_invalidos(self):
        a = series([1, 2, 3])
        b = [(a[1][0], 5), (a[2][0], 0), (date(2024, 2, 5), 7)]
        cal, m = eng.build_matrix({"A": a, "B": b, "C": [(a[0][0], None), (a[1][0], "x")]})
        assert cal == [a[0][0], a[1][0], a[2][0], date(2024, 2, 5)]
        assert m["A"] == [1.0, 2.0, 3.0, None]
        assert m["B"] == [None, 5.0, None, 7.0]
        assert "C" not in m

    def test_fines_de_mes_y_de_trimestre(self):
        cal = [date(2024, 1, 30), date(2024, 1, 31), date(2024, 2, 1), date(2024, 3, 29), date(2024, 4, 1),
               date(2024, 4, 2)]
        assert eng.month_end_indices(cal) == [1, 2, 3]    # la ultima sesion no cuenta (no hay t+1)
        assert eng.quarter_end_indices(cal) == [3]


class TestSimulate:
    CAL = days(4)

    def test_costes_y_curva_exactos(self):
        m = {"A": [100.0, 100.0, 110.0, 121.0]}
        net = eng._simulate(self.CAL, m, {0: {"A": 1.0}}, 0.001)
        assert net["equity"] == pytest.approx([1.0, 0.999, 0.999 * 1.1, 0.999 * 1.21])
        assert net["costs"] == pytest.approx(0.001)
        assert net["trades"] == [(1, pytest.approx(1.0))]
        gross = eng._simulate(self.CAL, m, {0: {"A": 1.0}}, 0.0)
        assert gross["equity"] == pytest.approx([1.0, 1.0, 1.1, 1.21])

    def test_ejecuta_en_t_mas_1_no_antes(self):
        m = {"A": [100.0, 150.0, 150.0, 150.0]}  # el salto de t a t+1 NO lo captura la orden de t
        net = eng._simulate(self.CAL, m, {0: {"A": 1.0}}, 0.0)
        assert net["equity"] == pytest.approx([1.0, 1.0, 1.0, 1.0])

    def test_pesos_parciales_dejan_caja_y_cobran_solo_lo_operado(self):
        m = {"A": [10.0, 10.0, 20.0, 20.0], "B": [10.0, 10.0, 10.0, 10.0]}
        net = eng._simulate(self.CAL, m, {0: {"A": 0.5, "B": 0.25}}, 0.01)
        # operado 0,75; coste 0,0075; escala 0,9925; A=0,49625 -> x2; B=0,248125; caja 0,248125
        assert net["costs"] == pytest.approx(0.0075)
        assert net["equity"][1] == pytest.approx(0.9925)
        assert net["equity"][2] == pytest.approx(0.9925 + 0.49625)

    def test_segunda_ejecucion_solo_cobra_la_rotacion(self):
        m = {"A": [10.0] * 5, "B": [10.0] * 5}
        net = eng._simulate(days(5), m, {0: {"A": 1.0}, 1: {"B": 1.0}}, 0.01)
        # 1ª: operado 1 -> coste 0,01; 2ª: vende 0,99 y compra 0,99 -> operado 1,98
        assert net["costs"] == pytest.approx(0.01 + 0.0198)
        assert net["equity"][2] == pytest.approx(0.99 - 0.0198)
        assert len(net["trades"]) == 2

    def test_sin_precio_se_conserva_y_se_liquida_tras_max_stale(self):
        n = 3 + eng.MAX_STALE
        m = {"A": [10.0, 10.0, 12.0] + [None] * eng.MAX_STALE}
        net = eng._simulate(days(n), m, {0: {"A": 1.0}}, 0.0)
        assert net["equity"][2] == pytest.approx(1.2)
        assert all(e == pytest.approx(1.2) for e in net["equity"][2:])
        assert net["events"] == []                      # exactamente MAX_STALE sesiones: aun no
        m["A"].append(None)
        net = eng._simulate(days(n + 1), m, {0: {"A": 1.0}}, 0.0)
        assert [e["ticker"] for e in net["events"]] == ["A"]
        assert str(eng.MAX_STALE) in net["events"][0]["evento"]
        assert net["equity"][-1] == pytest.approx(1.2)

    def test_valor_atascado_no_se_opera_y_el_resto_si(self):
        m = {"A": [10.0, 10.0, None, None], "B": [10.0, 10.0, 10.0, 10.0]}
        t = {0: {"A": 1.0}, 2: {"B": 1.0}}
        net = eng._simulate(days(4), m, t, 0.0)
        assert net["equity"][-1] == pytest.approx(1.0)
        assert net["trades"][1][0] == 3

    def test_objetivo_sin_precio_ese_dia_se_ignora(self):
        m = {"A": [10.0, None, 10.0]}
        net = eng._simulate(days(3), m, {0: {"A": 1.0}}, 0.0)
        assert net["equity"] == [1.0, 1.0, 1.0] and net["trades"][0][0] == 1

    def test_objetivo_vacio_vende_todo(self):
        m = {"A": [10.0, 10.0, 20.0, 20.0]}
        net = eng._simulate(days(4), m, {0: {"A": 1.0}, 1: {}}, 0.0)
        assert net["equity"] == pytest.approx([1.0, 1.0, 2.0, 2.0])   # vende al cierre de t+1 y se queda en caja


class TestMetrics:
    def test_valores_exactos(self):
        cal = [date(2024, 1, 1) + timedelta(days=i) for i in range(5)]
        out = eng._metrics(cal, [9.0, 2.0, 1.8, 1.98, 2.376], 1)
        assert out["sesiones"] == 3
        assert out["retorno_total"] == pytest.approx(0.188)
        rets = [-0.1, 0.1, 0.2]
        mean = sum(rets) / 3
        sd = math.sqrt(sum((r - mean) ** 2 for r in rets) / 3)
        assert out["volatilidad_anual"] == pytest.approx(sd * math.sqrt(252))
        assert out["sharpe_anual"] == pytest.approx(mean / sd * math.sqrt(252))
        assert out["max_drawdown"] == pytest.approx(-0.1)
        years = 3 / 365.25
        assert out["cagr"] == pytest.approx(1.188 ** (1 / years) - 1)
        assert out["max_drawdown"] == pytest.approx(-0.1)

    def test_muestra_corta_es_none_no_cero(self):
        out = eng._metrics(days(3), [1.0, 1.1], 0)
        assert out["sesiones"] == 1 and out["cagr"] is None and out["sharpe_anual"] is None

    def test_sin_varianza_no_inventa_sharpe(self):
        out = eng._metrics(days(4), [1.0, 1.0, 1.0, 1.0], 0)
        assert out["sharpe_anual"] is None and out["volatilidad_anual"] is None
        assert out["max_drawdown"] == 0.0 and out["retorno_total"] == 0.0

    def test_cartera_a_cero_no_da_cagr(self):
        out = eng._metrics(days(4), [1.0, 0.5, 0.0, 0.0], 0)
        assert out == {"sesiones": 3, "retorno_total": -1.0, "cagr": None, "volatilidad_anual": None,
                       "sharpe_anual": None, "max_drawdown": -1.0}


class TestTemplates:
    def test_momentum_elige_el_mejor_y_desempata_por_ticker(self):
        cal = days(70)
        up = [100 + i for i in range(70)]
        down = [100 - i * 0.5 for i in range(70)]
        _, m = eng.build_matrix({"UP": series(up), "DOWN": series(down), "TIE": series(up)})
        t = eng.momentum_targets(cal, m, top_n=1, lookback=10, skip=2)
        assert t and all(w == {"TIE": 1.0} for w in t.values())
        t2 = eng.momentum_targets(cal, m, top_n=2, lookback=10, skip=2)
        assert all(w == {"TIE": 0.5, "UP": 0.5} for w in t2.values())

    def test_momentum_exige_historia_y_precio_en_los_tres_puntos(self):
        cal = days(70)
        m = {"A": [None] * 30 + [10.0] * 40, "B": [10.0 + i for i in range(70)]}
        t = eng.momentum_targets(cal, m, top_n=2, lookback=10, skip=2)
        first = min(t)
        assert all(set(w) == {"A", "B"} or k < 40 for k, w in t.items())
        assert first >= 10 and all(set(w) == {"B"} for k, w in t.items() if k < 40)
        assert eng.momentum_targets(cal, {"A": [None] * 70}, top_n=1, lookback=10, skip=2) == {}
        assert eng.momentum_targets(cal, m, top_n=1, lookback=100, skip=2) == {}

    @pytest.mark.parametrize("kw", [{"top_n": 0}, {"top_n": 1, "skip": 5, "lookback": 5}, {"top_n": 1, "skip": -1}])
    def test_momentum_valida_parametros(self, kw):
        with pytest.raises(ValueError):
            eng.momentum_targets(days(5), {}, **kw)

    def test_sma_invierte_con_cruce_alcista_y_sale_con_bajista(self):
        vals = [10, 10, 10, 11, 12, 13, 12, 9, 8, 7]
        cal = days(len(vals))
        t = eng.sma_targets(cal, [float(v) for v in vals], "X", fast=2, slow=4)
        assert t[3] == {"X": 1.0} and t[4] == {"X": 1.0}
        assert t[8] == {} and sorted(t) == list(range(3, 9)) + [] or sorted(t) == list(range(3, 9))
        assert 9 not in t                                   # la ultima sesion no tiene t+1

    def test_sma_igualdad_es_caja_y_hueco_en_ventana_omite(self):
        cal = days(6)
        assert eng.sma_targets(cal, [5.0] * 6, "X", fast=1, slow=3)[2] == {}
        t = eng.sma_targets(cal, [1.0, None, 3.0, 4.0, 5.0, 6.0], "X", fast=1, slow=3)
        assert sorted(t) == [4]

    @pytest.mark.parametrize("fs", [(0, 3), (3, 3), (5, 3)])
    def test_sma_valida_parametros(self, fs):
        with pytest.raises(ValueError):
            eng.sma_targets(days(5), [1.0] * 5, "X", fast=fs[0], slow=fs[1])

    def test_rebalance_pesos_iguales_solo_con_precio(self):
        cal = [date(2024, 1, 30), date(2024, 1, 31), date(2024, 2, 1), date(2024, 3, 28), date(2024, 3, 29),
               date(2024, 4, 1)]
        m = {"A": [1.0] * 6, "B": [None, 1.0, 1.0, 1.0, 1.0, 1.0], "C": [1.0, None, 1.0, 1.0, 1.0, 1.0]}
        mensual = eng.rebalance_targets(cal, m, frequency="mensual")
        assert mensual[1] == {"A": 0.5, "B": 0.5}
        assert sorted(mensual) == [1, 2, 4]
        assert sorted(eng.rebalance_targets(cal, m, frequency="trimestral")) == [4]
        with pytest.raises(ValueError):
            eng.rebalance_targets(cal, m, frequency="semanal")
        assert eng.rebalance_targets(cal, {"A": [None] * 6}, frequency="mensual") == {}


class TestNoLookahead:
    def test_cambiar_el_futuro_no_cambia_senales_ni_curva_pasadas(self):
        n = 400
        base = {
            "A": [100 + (i % 17) * 0.9 + i * 0.05 for i in range(n)],
            "B": [100 + (i % 11) * 1.3 - i * 0.02 for i in range(n)],
            "C": [100 + (i % 23) * 0.4 + i * 0.01 for i in range(n)],
        }
        cut = 300
        altered = {k: v[:cut] + [x * 3 + 50 for x in v[cut:]] for k, v in base.items()}
        cal = days(n)

        def run(prices):
            m = {k: list(v) for k, v in prices.items()}
            t = eng.momentum_targets(cal, m, top_n=2, lookback=60, skip=5)
            return t, eng._simulate(cal, m, t, 0.001)

        t1, s1 = run(base)
        t2, s2 = run(altered)
        assert {k: v for k, v in t1.items() if k < cut} == {k: v for k, v in t2.items() if k < cut}
        assert s1["equity"][:cut] == s2["equity"][:cut]
        assert s1["equity"][-1] != s2["equity"][-1]


class TestRunStrategy:
    def prices(self, n=400):
        return {
            "A": series([100 + i * 0.3 + (i % 7) for i in range(n)]),
            "B": series([100 - i * 0.05 + (i % 5) for i in range(n)]),
        }

    def test_rebalance_completo_serializable_y_con_supuestos(self):
        px = self.prices()
        out = eng.run_strategy("rebalance", {"frequency": "mensual"}, px, px["A"])
        json.dumps(out)
        assert out["plantilla"] == "rebalance" and out["parametros"] == {"frequency": "mensual"}
        assert out["supuestos"] == {"etiqueta": "supuesto", "comision_bps": 5.0, "slippage_bps": 5.0,
                                    "version": "supuesto-v1|comision_bps=5|slippage_bps=5"}
        assert out["neto"]["retorno_total"] < out["bruto"]["retorno_total"]
        assert out["costes_totales"] > 0 and out["operaciones"] > 10 and out["rotacion_anual"] > 0
        assert out["inferencia_sharpe"]["validation_claim"] is False
        assert out["inferencia_sharpe"]["trials"] is None
        assert out["benchmark"]["sesiones"] > 0 and out["inicio"] < out["fin"]
        assert any("Costes por defecto" in a for a in out["avisos"])
        assert any("supervivencia" in a for a in out["avisos"])

    def test_costes_cero_igualan_bruto_y_neto(self):
        px = self.prices()
        out = eng.run_strategy("rebalance", {}, px, px["A"], CostAssumptions(0, 0))
        assert out["bruto"] == out["neto"] and out["costes_totales"] == 0
        assert out["parametros"] == {}

    def test_momentum_y_sma(self):
        px = self.prices(500)
        mom = eng.run_strategy("momentum", {"top_n": 1}, px, px["A"])
        assert mom["operaciones"] > 0 and mom["neto"]["sesiones"] > 100
        sma = eng.run_strategy("sma_cross", {"fast": 10, "slow": 50}, {"A": px["A"]}, px["A"])
        assert sma["plantilla"] == "sma_cross" and sma["operaciones"] > 0
        mom10 = eng.run_strategy("momentum", {}, px, px["A"])
        assert mom10["parametros"] == {}

    def test_sma_exige_un_ticker(self):
        px = self.prices()
        with pytest.raises(ValueError, match="un solo ticker"):
            eng.run_strategy("sma_cross", {"fast": 2, "slow": 5}, px, px["A"])

    def test_errores_de_entrada(self):
        px = self.prices(10)
        with pytest.raises(ValueError, match="Plantilla desconocida"):
            eng.run_strategy("magia", {}, px, px["A"])
        with pytest.raises(ValueError, match="Datos insuficientes"):
            eng.run_strategy("rebalance", {}, {"A": series([1.0, 2.0])}, [])
        with pytest.raises(ValueError, match="Datos insuficientes"):
            eng.run_strategy("rebalance", {}, {"A": series([None, None, None, None])}, [])

    def test_historia_insuficiente_no_inventa_resultados(self):
        px = self.prices(100)
        out = eng.run_strategy("momentum", {"top_n": 1}, px, px["A"])
        assert out["operaciones"] == 0 and out["neto"] is None and out["bruto"] is None
        assert out["supuestos"]["etiqueta"] == "supuesto" and out["benchmark"] is None
        assert "Historia insuficiente" in out["avisos"][-1] and out["eventos"] == []

    def test_benchmark_sin_precio_en_el_inicio(self):
        px = self.prices()
        late = px["A"][300:]
        out = eng.run_strategy("rebalance", {}, px, late)
        assert out["benchmark"] is None
        assert any("benchmark" in a for a in out["avisos"])


class TestFronteras:
    def test_primer_fin_de_mes_con_exactamente_lookback_sesiones(self):
        cal = days(6)                                   # 29-ene..5-feb; fin de mes en indice 2
        m = {"A": [10.0, 11.0, 12.0, 12.0, 12.0, 12.0]}
        assert list(eng.momentum_targets(cal, m, top_n=1, lookback=2, skip=1)) == [2]
        assert list(eng.momentum_targets(cal, m, top_n=1, lookback=2, skip=0)) == [2]

    def test_exige_precio_en_cada_uno_de_los_tres_puntos(self):
        cal = days(6)
        for hole in (0, 1, 2):
            row = [10.0, 11.0, 12.0, 12.0, 12.0, 12.0]
            row[hole] = None
            assert eng.momentum_targets(cal, {"A": row}, top_n=1, lookback=2, skip=1) == {}

    def test_meses_sin_candidatos_no_cortan_los_siguientes(self):
        cal = days(120)
        m = {"A": [None] * 50 + [10.0 + i for i in range(70)]}
        t = eng.momentum_targets(cal, m, top_n=1, lookback=10, skip=2)
        assert len(t) >= 1 and min(t) >= 60

    def test_puntua_por_cociente_no_por_producto(self):
        cal = days(6)
        m = {"A": [100.0, 80.0, 60.0, 60.0, 60.0, 60.0], "B": [1.0, 0.9, 0.7, 0.7, 0.7, 0.7]}
        t = eng.momentum_targets(cal, m, top_n=1, lookback=2, skip=0)
        assert t[2] == {"B": 1.0}       # B: 0,7 ; A: 0,6 (el producto daria A)

    def test_mensajes_de_error(self):
        with pytest.raises(ValueError, match="^top_n debe ser >= 1 y 0 <= skip < lookback$"):
            eng.momentum_targets(days(5), {}, top_n=0)
        with pytest.raises(ValueError, match="^fast debe ser >= 1 y menor que slow$"):
            eng.sma_targets(days(5), [1.0] * 5, "X", fast=3, slow=3)
        with pytest.raises(ValueError, match="^frequency debe ser 'mensual' o 'trimestral'$"):
            eng.rebalance_targets(days(5), {}, frequency="x")
        with pytest.raises(ValueError, match="^Los costes deben ser números entre 0 y 1000 puntos básicos$"):
            CostAssumptions(commission_bps=-1)

    def test_fin_de_mes_usa_solo_fecha_actual_y_siguiente(self):
        cal = [date(2023, 12, 29), date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)]
        assert eng.month_end_indices(cal) == [0]

    def test_sma_promedia_la_ventana_rapida(self):
        vals = [10.0, 10.0, 10.0, 10.0, 10.0, 20.0, 20.0, 20.0, 20.0]
        t = eng.sma_targets(days(9), vals, "X", fast=3, slow=5)
        assert t[5] == {"X": 1.0} and t[4] == {}      # solo tras el salto la media corta supera a la larga


class TestMetricasBorde:
    def test_dos_retornos_ya_son_suficientes(self):
        out = eng._metrics(days(4), [1.0, 1.1, 1.21], 0)
        assert out["sesiones"] == 2 and out["retorno_total"] == pytest.approx(0.21) and out["cagr"] is not None

    def test_ruina_con_base_distinta_de_uno(self):
        out = eng._metrics(days(4), [2.0, 0.0, 1.0], 0)
        assert out["retorno_total"] == pytest.approx(-0.5) and out["sesiones"] == 2 and out["max_drawdown"] == -1.0

    def test_ratio_extremo_en_tramo_corto_no_desborda_cagr(self):
        # Repro: ratio ~1e11 en 2 dias -> ratio**(1/years) desbordaba float
        # (OverflowError) y retorno_total podia quedar inf (JSON invalido).
        # Ahora: None (no representable), nunca una excepcion ni un 0 inventado.
        out = eng._metrics(days(4), [1.0, 1.0e11, 1.0e11], 0)
        assert out["cagr"] is None and math.isfinite(out["retorno_total"])
        out = eng._metrics(days(4), [1.0, float("inf")], 0)
        assert out["retorno_total"] is None and out["cagr"] is None

    def test_run_strategy_con_saltos_extremos_no_desborda_y_serializa(self):
        # Repro de fuzz (OverflowError en el CAGR anualizado): saltos 1e-9 -> 100
        # con la estrategia invertida desbordaban float al anualizar el tramo.
        start = date(2020, 1, 1)
        vals = [float("nan"), -1.0, 1e-9, 50.0, -1.0, 100.0, 50.0, 100.0, 0.0, -1.0,
                100.0, 1e-9, 50.0, 50.0, -1.0, 0.0, 100.0, 50.0, 100.0, 100.0,
                100.0, 1e-9, 0.0, float("nan"), -1.0, 50.0, 1e-9, float("nan"), 50.0, 100.0]
        cal = [start + timedelta(days=i) for i in range(len(vals))]
        prices = {"X": list(zip(cal, vals, strict=True))}
        bench = [(d, 100.0) for d in cal]
        out = eng.run_strategy("sma_cross", {"fast": 2, "slow": 5}, prices, bench)
        json.dumps(out, allow_nan=False)
        assert out["neto"]["cagr"] is None

    def test_benchmark_arrastra_el_ultimo_precio_real_y_none_sin_base(self):
        cal = days(5)
        px = [(cal[0], 10.0), (cal[2], 12.0), (cal[4], 15.0)]
        assert eng._benchmark_equity(cal, px, 0) == pytest.approx([1.0, 1.0, 1.2, 1.2, 1.5])
        assert eng._benchmark_equity(cal, px, 2) == pytest.approx([1.0, 1.0, 1.25])
        assert eng._benchmark_equity(cal, [(cal[2], 12.0)], 0) is None
        assert eng._benchmark_equity(cal, [(cal[0], 10.0), (cal[4], "x")], 0) == pytest.approx([1.0] * 5)


class TestCosteEquilibrio:
    def test_formula_exacta_unitaria(self):
        bruto = {"cagr": 0.12}
        bench = {"cagr": 0.04}
        valor, aviso = eng._coste_equilibrio(bruto, bench, 2.0)
        assert valor == pytest.approx(10000 * 0.08 / 2.0)  # 400 bp por lado
        assert "aproximación lineal" in aviso

    def test_none_sin_benchmark_o_sin_cagr(self):
        assert eng._coste_equilibrio({"cagr": 0.1}, None, 1.0) == (None, None)
        assert eng._coste_equilibrio({"cagr": None}, {"cagr": 0.05}, 1.0) == (None, None)
        assert eng._coste_equilibrio({"cagr": 0.1}, {"cagr": None}, 1.0) == (None, None)

    def test_none_sin_rotacion_con_aviso_exacto(self):
        valor, aviso = eng._coste_equilibrio({"cagr": 0.1}, {"cagr": 0.05}, 0.0)
        assert valor is None
        assert aviso == "Sin rotación: el coste de equilibrio no está definido (la estrategia apenas opera)."

    def test_none_si_el_bruto_ya_pierde(self):
        valor, aviso = eng._coste_equilibrio({"cagr": 0.03}, {"cagr": 0.05}, 1.0)
        assert valor is None
        assert aviso.startswith("El bruto ya queda por debajo del benchmark")
        assert eng._coste_equilibrio({"cagr": 0.05}, {"cagr": 0.05}, 1.0)[0] is None  # empate: sin ventaja

    def test_end_to_end_valor_y_propiedad(self):
        # A sube 0,01 %/dia, B plano, rebalanceo mensual 50/50; benchmark plano. Ventaja bruta
        # pequena: el equilibrio cae en el rango realista de bp, donde la aproximacion lineal es fina.
        n = 260
        cal = days(n)
        px = {"A": series([100.0 * 1.0001 ** i for i in range(n)]), "B": series([50.0] * n)}
        out = eng.run_strategy("rebalance", {"frequency": "mensual"}, px, px["B"])
        # Los campos de salida van redondeados a 6 decimales: la recombinacion pierde precision
        esperado = 10000 * (out["bruto"]["cagr"] - out["benchmark"]["cagr"]) / out["rotacion_anual"]
        assert out["coste_equilibrio_bp_lado"] == pytest.approx(esperado, rel=1e-4)
        r_star = out["coste_equilibrio_bp_lado"]
        assert r_star > 0
        # Propiedad de cierre: al coste de equilibrio el neto empata al benchmark (2o orden, compounding)
        mitad = r_star / 2
        out_eq = eng.run_strategy("rebalance", {"frequency": "mensual"}, px, px["B"],
                                  CostAssumptions(mitad, mitad))
        assert out_eq["neto"]["cagr"] == pytest.approx(out["benchmark"]["cagr"], abs=2e-3)
        # A un 10 % menos de coste gana al benchmark; a un 10 % mas, pierde
        for factor, gana in ((0.9, True), (1.1, False)):
            c = r_star * factor / 2
            out_f = eng.run_strategy("rebalance", {"frequency": "mensual"}, px, px["B"],
                                     CostAssumptions(c, c))
            assert (out_f["neto"]["cagr"] > out["benchmark"]["cagr"]) == gana

    def test_aviso_en_salida_cuando_no_hay_equilibrio(self):
        n = 70
        px = {"A": series([10.0] * n)}
        out = eng.run_strategy("rebalance", {"frequency": "mensual"}, px, px["A"])
        assert out["avisos"][-1].startswith("El bruto ya queda por debajo del benchmark")


class TestSalidaExacta:
    def test_resultado_vacio_completo(self):
        px = {"A": series([100 + i for i in range(100)])}
        out = eng.run_strategy("momentum", {"top_n": 1}, px, px["A"], CostAssumptions(2, 3))
        assert out == {
            "plantilla": "momentum", "parametros": {"top_n": 1},
            "supuestos": {"etiqueta": "supuesto", "comision_bps": 2, "slippage_bps": 3,
                          "version": "supuesto-v1|comision_bps=2|slippage_bps=3"},
            "inicio": None, "fin": None, "bruto": None, "neto": None, "benchmark": None,
            "costes_totales": None, "operaciones": 0, "rotacion_anual": None,
            "coste_equilibrio_bp_lado": None, "inferencia_sharpe": None,
            "eventos": [],
            "avisos": out["avisos"],
        }
        assert out["avisos"][-1] == "Historia insuficiente: la estrategia no llegó a operar."
        assert len(out["avisos"]) == 5

    def test_mensaje_de_datos_insuficientes(self):
        with pytest.raises(ValueError, match="^Datos insuficientes para ejecutar el backtest$"):
            eng.run_strategy("rebalance", {}, {"A": series([1.0, 2.0])}, [])

    def test_inferencia_usa_los_retornos_netos(self):
        px = {"A": series([100 + i * 0.3 + (i % 7) for i in range(400)]),
              "B": series([100 - i * 0.05 + (i % 5) for i in range(400)])}
        out = eng.run_strategy("rebalance", {}, px, px["A"])
        inf = out["inferencia_sharpe"]
        assert inf["n_observations"] == out["neto"]["sesiones"]
        assert inf["sharpe_per_period"] * math.sqrt(252) == pytest.approx(out["neto"]["sharpe_anual"], abs=1e-3)
        assert inf["status"] == "asymptotic_diagnostic" and inf["frequency"] == "daily"


class TestMetricasClaves:
    def test_muestra_corta_dict_completo(self):
        assert eng._metrics(days(3), [1.0, 1.1], 0) == {
            "sesiones": 1, "retorno_total": None, "cagr": None, "volatilidad_anual": None,
            "sharpe_anual": None, "max_drawdown": None}

    def test_dict_completo_con_valores(self):
        cal = [date(2024, 1, 1) + timedelta(days=i) for i in range(4)]
        out = eng._metrics(cal, [2.0, 1.0, 1.5, 1.5], 0)
        assert set(out) == {"sesiones", "retorno_total", "cagr", "volatilidad_anual", "sharpe_anual",
                            "max_drawdown"}
        assert out["max_drawdown"] == pytest.approx(-0.5)       # el pico es la base, no la segunda sesion
        assert out["retorno_total"] == pytest.approx(-0.25) and out["sesiones"] == 3

    def test_sin_caida_el_drawdown_es_cero(self):
        assert eng._metrics(days(4), [1.0, 1.1, 1.2, 1.3], 0)["max_drawdown"] == 0.0


class TestCierreDeSupervivientes:
    def test_cagr_con_horizonte_de_anos_no_enmascara_errores_de_signo(self):
        cal = [date(2020, 1, 1) + timedelta(days=365 * i) for i in range(3)]
        out = eng._metrics(cal, [1.0, 1.1, 1.21], 0)
        years = 730 / 365.25
        assert out["cagr"] == pytest.approx(1.21 ** (1 / years) - 1, abs=1e-9)
        assert abs(out["cagr"] - 0.1) < 0.002

    def test_cagr_negativo_con_cierre_por_debajo_de_uno(self):
        cal = [date(2020, 1, 1) + timedelta(days=365 * i) for i in range(3)]
        out = eng._metrics(cal, [1.0, 1.5, 0.8], 0)
        assert out["cagr"] == pytest.approx(0.8 ** (1 / (730 / 365.25)) - 1, abs=1e-9) and out["cagr"] < 0

    def test_mismas_fechas_no_dividen_por_cero(self):
        cal = [date(2024, 1, 2)] * 3
        assert eng._metrics(cal, [1.0, 1.1, 1.2], 0)["cagr"] is None

    def test_redondeo_a_seis_decimales(self):
        assert eng._round({"a": [0.12345678, 1]}) == {"a": [0.123457, 1]}

    def test_rotacion_con_valor_atascado_usa_la_cartera_total(self):
        m = {"A": [10.0, 10.0, 20.0, None, None], "B": [10.0] * 5}
        net = eng._simulate(days(5), m, {0: {"A": 0.5}, 2: {"B": 1.0}}, 0.0)
        assert net["trades"][1][0] == 3 and net["trades"][1][1] == pytest.approx(0.5 / 1.5)

    def test_primera_ejecucion_con_posicion_sin_precio_inmediato_no_liquida_antes_de_tiempo(self):
        m = {"A": [10.0, 10.0] + [None] * eng.MAX_STALE}
        net = eng._simulate(days(2 + eng.MAX_STALE), m, {0: {"A": 1.0}}, 0.0)
        assert net["events"] == []

    def test_liquidacion_suma_a_la_caja_y_registra_evento_exacto(self):
        n = 2 + eng.MAX_STALE + 1
        m = {"A": [10.0, 10.0] + [None] * (eng.MAX_STALE + 1)}
        cal = days(n)
        net = eng._simulate(cal, m, {0: {"A": 0.5}}, 0.0)
        assert net["events"] == [{"fecha": cal[-1].isoformat(), "ticker": "A",
                                  "evento": f"sin precio más de {eng.MAX_STALE} sesiones: liquidada a su último valor"}]
        assert net["equity"][-1] == pytest.approx(1.0)

    def test_rebalanceo_a_la_baja_cobra_la_diferencia_y_no_la_suma(self):
        m = {"A": [10.0] * 4, "B": [10.0] * 4}
        net = eng._simulate(days(4), m, {0: {"A": 1.0}, 1: {"A": 0.5}}, 0.01)
        # 1ª: operado 1,0 (coste 0,01, A=0,99). 2ª: operado |0,495-0,99| = 0,495 -> coste 0,00495
        assert net["costs"] == pytest.approx(0.01 + 0.00495)
        assert net["trades"][1][1] == pytest.approx(0.495 / 0.99)


AVISOS = [
    "Resultado histórico: no es una predicción ni un consejo de inversión.",
    "Sin impuestos; caja sin rendimiento; ejecución al cierre ajustado del día siguiente a la señal.",
    "Costes por defecto de 5 pb de comisión y 5 pb de slippage: supuesto, no dato de mercado.",
    "Sesgo de supervivencia posible: el universo actual puede omitir valores dados de baja.",
]


class TestRunStrategyExacto:
    def test_golden_valor_constante(self):
        n = 70
        cal = days(n)
        px = {"A": series([10.0] * n)}
        out = eng.run_strategy("rebalance", {"frequency": "mensual"}, px, px["A"])
        ends = eng.month_end_indices(cal)
        years = (cal[-1] - cal[ends[0]]).days / 365.25
        assert out["inicio"] == cal[ends[0]].isoformat() and out["fin"] == cal[-1].isoformat()
        assert out["operaciones"] == len(ends)
        assert out["costes_totales"] == pytest.approx(0.001)
        assert out["rotacion_anual"] == pytest.approx(1.0 / years, abs=1e-5)
        assert out["neto"]["sesiones"] == n - 1 - ends[0]
        assert out["benchmark"]["sesiones"] == out["neto"]["sesiones"]
        assert out["benchmark"]["retorno_total"] == 0.0
        assert out["eventos"] == []
        assert out["coste_equilibrio_bp_lado"] is None  # bruto = benchmark = 0: sin ventaja que medir
        assert out["avisos"] == AVISOS + [
            "El bruto ya queda por debajo del benchmark: no hay coste de equilibrio positivo; "
            "la ventaja no existe antes de costes."]

    def test_aviso_de_benchmark_exacto(self):
        px = {"A": series([10.0 + i for i in range(70)])}
        out = eng.run_strategy("rebalance", {}, px, [])
        assert out["avisos"] == AVISOS + ["Sin precio del benchmark en la fecha de inicio: comparación no disponible."]

    def test_calendario_de_tres_dias_no_revienta(self):
        out = eng.run_strategy("rebalance", {}, {"A": series([1.0, 1.0, 1.0])}, [])
        assert out["operaciones"] == 0

    def test_parametros_por_defecto_y_explicitos(self):
        n = 330
        px = {f"T{k}": series([100.0 * (1 + 0.001 * (k + 1) * (1 + (i % 9) / 9) * i / 10) for i in range(n)])
              for k in range(12)}
        bench = px["T0"]

        def core(o):
            return {k: v for k, v in o.items() if k != "parametros"}

        d = eng.run_strategy("momentum", {}, px, bench)
        assert core(d) == core(eng.run_strategy("momentum", {"top_n": 10}, px, bench))
        assert core(d) != core(eng.run_strategy("momentum", {"top_n": 11}, px, bench))
        assert core(d) != core(eng.run_strategy("momentum", {"top_n": 3}, px, bench))
        m = eng.run_strategy("rebalance", {}, px, bench)
        assert core(m) == core(eng.run_strategy("rebalance", {"frequency": "mensual"}, px, bench))
        q = eng.run_strategy("rebalance", {"frequency": "trimestral"}, px, bench)
        assert q["operaciones"] < m["operaciones"]

    def test_mensaje_sma_un_ticker(self):
        px = {"A": series([1.0] * 10), "B": series([1.0] * 10)}
        with pytest.raises(ValueError, match="^sma_cross usa un solo ticker$"):
            eng.run_strategy("sma_cross", {"fast": 2, "slow": 4}, px, px["A"])


class TestAuditoriaA3:
    def test_max_stale_es_cinco(self):
        assert eng.MAX_STALE == 5

    def test_dos_huecos_no_consecutivos_no_liquidan_aunque_sumen_mas_de_max_stale(self):
        row = [10.0, 10.0, None, None, None, 10.0, None, None, None, 10.0]   # 6 sin precio en total, nunca 6 seguidos
        net = eng._simulate(days(len(row)), {"A": row}, {0: {"A": 1.0}}, 0.0)
        assert net["events"] == []
        assert net["equity"] == pytest.approx([1.0] * len(row))

    def test_racha_de_max_stale_mas_uno_si_liquida_aunque_haya_precio_despues(self):
        row = [10.0, 10.0] + [None] * (eng.MAX_STALE + 1) + [10.0]
        net = eng._simulate(days(len(row)), {"A": row}, {0: {"A": 1.0}}, 0.0)
        assert [e["ticker"] for e in net["events"]] == ["A"]

    def test_drawdown_de_curva_que_sube_y_luego_baja(self):
        assert eng._metrics(days(5), [1.0, 2.0, 1.0, 1.0, 1.0], 0)["max_drawdown"] == pytest.approx(-0.5)

    def test_benchmark_alineado_en_la_fecha_de_inicio(self):
        n = 70
        cal = days(n)
        px = {"A": series([10.0] * n)}
        bench = [(d, 100.0 * 1.01 ** i) for i, d in enumerate(cal)]
        out = eng.run_strategy("rebalance", {}, px, bench)
        start = eng.month_end_indices(cal)[0]
        assert out["inicio"] == cal[start].isoformat()
        assert out["benchmark"]["retorno_total"] == pytest.approx(1.01 ** (n - 1 - start) - 1, abs=1e-6)
        assert eng._benchmark_equity(cal, bench, start)[0] == 1.0

    def test_precio_infinito_no_es_dato(self):
        _, m = eng.build_matrix({"A": [(D0, float("inf")), (D0 + timedelta(days=1), 5.0)],
                                 "B": [(D0, float("-inf")), (D0, float("nan"))]})
        assert m == {"A": [None, 5.0]}

    def test_umbral_de_desviacion_en_series_casi_constantes(self):
        flat = [1.0, 1.0 + 1e-15, 1.0, 1.0 + 1e-15, 1.0]
        assert eng._metrics(days(5), flat, 0)["sharpe_anual"] is None
        wiggle = [1.0, 1.001, 1.0, 1.001, 1.0]
        out = eng._metrics(days(5), wiggle, 0)
        assert out["volatilidad_anual"] is not None and out["sharpe_anual"] is not None

class TestCosteEquilibrioCierreMutantes:
    def test_frontera_rotacion_exactamente_epsilon(self):
        from app.services.strategy_lab_engine import _coste_equilibrio
        valor, aviso = _coste_equilibrio({"cagr": 0.10}, {"cagr": 0.05}, 1e-12)
        assert valor is None
        assert aviso == ("Sin rotación: el coste de equilibrio no está definido "
                         "(la estrategia apenas opera).")
        # Justo por encima de la frontera si hay valor.
        valor2, _ = _coste_equilibrio({"cagr": 0.10}, {"cagr": 0.05}, 1e-12 + 1e-13)
        assert valor2 is not None

    def test_aviso_aproximacion_lineal_texto_exacto(self):
        from app.services.strategy_lab_engine import _coste_equilibrio
        valor, aviso = _coste_equilibrio({"cagr": 0.12}, {"cagr": 0.05}, 2.0)
        assert valor == pytest.approx(350.0)
        assert aviso == ("Coste de equilibrio: aproximación lineal sobre el turnover real; a mayor "
                         "coste por lado que ese valor, el neto cae por debajo del benchmark.")

    def test_metricas_benchmark_desde_el_inicio(self):
        # Benchmark con tendencia: las metricas usan la curva completa desde el indice 0.
        n = 260
        px = {"A": series([100.0 * 1.002 ** i for i in range(n)]),
              "B": series([50.0 * 1.001 ** i for i in range(n)])}
        out = eng.run_strategy("rebalance", {"frequency": "mensual"}, px, px["B"],
                               CostAssumptions(5.0, 5.0))
        i0 = (date.fromisoformat(out["inicio"]) - D0).days
        assert out["benchmark"]["retorno_total"] == pytest.approx(1.001 ** (n - 1 - i0) - 1,
                                                                  rel=1e-6)
        fin = date.fromisoformat(out["fin"])
        years = (fin - date.fromisoformat(out["inicio"])).days / 365.25
        assert out["benchmark"]["cagr"] == pytest.approx(
            (1.001 ** (n - 1 - i0)) ** (1 / years) - 1, rel=1e-6)
        # El coste de equilibrio usa las metricas del benchmark desde el indice 0 de su curva.
        cagr_b = (1.001 ** (n - 1 - i0)) ** (1 / years) - 1
        esperado_eq = 10000 * (out["bruto"]["cagr"] - cagr_b) / out["rotacion_anual"]
        assert out["coste_equilibrio_bp_lado"] == pytest.approx(esperado_eq, rel=1e-4)


def test_metricas_curva_con_inf_devuelve_nd_no_excepcion():
    # Equity que desborda a inf: los retornos inf/nan no son metricas. Antes del
    # arreglo pstdev lanzaba AttributeError (statistics._convert) y el drawdown
    # salia 0.0 inventado (min(0, nan) == 0).
    cal = [date(2024, 1, 1) + timedelta(days=i) for i in range(5)]
    for eq in ([1.0, math.inf, math.inf, math.inf], [1.0, 2.0, 4.0, math.inf, math.inf]):
        m = eng._metrics(cal, eq, 0)
        assert m["retorno_total"] is None and m["cagr"] is None
        assert m["volatilidad_anual"] is None and m["sharpe_anual"] is None
        assert m["max_drawdown"] is None


def test_metricas_retornos_enormes_no_representables_son_nd_no_inf():
    # Equity ~1e308 oscilando: la varianza desborda float al anualizar la vol
    # (statistics la calcula exacta y su conversion a float da inf o OverflowError).
    # La convencion del modulo: None, nunca inf ni excepcion.
    cal = [date(2024, 1, 1) + timedelta(days=i) for i in range(6)]
    eq = [1.0, 1e308, 1.0, 1e308, 1.0, 1e308]
    m = eng._metrics(cal, eq, 0)
    assert m["retorno_total"] is not None and math.isfinite(m["retorno_total"])  # ratio 1e308: finito
    assert m["cagr"] is None  # 1e308 anualizado en dias: no representable
    assert m["volatilidad_anual"] is None  # sd ~1e308 -> al anualizar desborda: None, no inf
    assert m["sharpe_anual"] is None
    assert m["max_drawdown"] is not None and math.isfinite(m["max_drawdown"])


def test_metricas_curva_con_nan_es_nd_completa():
    # [1, nan, 1]: extremos finitos -> antes retorno_total y cagr salian 0.0
    # inventados. Con cualquier no finito en la curva, TODAS las metricas son N/D.
    cal = [date(2024, 1, 1) + timedelta(days=i) for i in range(3)]
    m = eng._metrics(cal, [1.0, math.nan, 1.0], 0)
    assert m["sesiones"] == 2
    assert m["retorno_total"] is None and m["cagr"] is None
    assert m["volatilidad_anual"] is None and m["sharpe_anual"] is None
    assert m["max_drawdown"] is None
