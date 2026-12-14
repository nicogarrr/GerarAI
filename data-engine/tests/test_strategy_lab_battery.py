"""Bateria del Laboratorio: reglas tecnicas causales, descarte declarado, contador global y DSR. Series sinteticas."""

from __future__ import annotations

import math
import random
from datetime import date, timedelta

import pytest

from app.services import strategy_lab_battery as b
from app.services import strategy_lab_engine as engine
from app.services.strategy_lab_overfitting import expected_max_sharpe
from app.services.strategy_lab_validation import GAP_WARN, annual_sharpe
from app.services.technical_indicators import macd, rsi

SMALL = {"train": 300, "test": 150, "holdout": 150}


def days(n):
    out, d = [], date(2019, 1, 1)
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(1)
    return out


def walk(n, seed, mu=0.0004, sd=0.01):
    rng = random.Random(seed)
    p, out = 100.0, []
    for d in days(n):
        p *= 1 + rng.gauss(mu, sd)
        out.append((d, p))
    return out


def universe(n=900, tickers=6):
    return {f"T{i}": walk(n, 10 + i) for i in range(tickers)}, walk(n, 99)


def row_of(series):
    return [p for _, p in series]


class TestWindow:
    def test_ultimas_sesiones_y_huecos(self):
        assert b._window([1.0, 2.0, 3.0, 4.0], 3, 2) == [3.0, 4.0]
        assert b._window([1.0, 2.0, 3.0, 4.0], 1, 5) == [1.0, 2.0]
        assert b._window([1.0, None, 3.0], 2, 3) is None
        assert b._window([1.0, None, 3.0], 2, 1) == [3.0]


class TestTechnicalTargets:
    def test_macd_primer_indice_y_sentido(self):
        up = [(d, 100 * 1.01**i) for i, d in enumerate(days(120))]
        t = b.macd_targets([d for d, _ in up], row_of(up), "X", fast=12, slow=26, signal=9)
        assert min(t) == 26 + 9 - 2 and max(t) == 118
        assert all(v == {"X": 1.0} for v in t.values())
        down = [(d, 300 - 0.02 * i * i) for i, d in enumerate(days(120))]
        t = b.macd_targets([d for d, _ in down], row_of(down), "X", fast=12, slow=26, signal=9)
        assert t[118] == {} and t[100] == {}

    def test_macd_serie_plana_no_entra_y_usa_la_senal_pedida(self):
        cal = days(80)
        flat = b.macd_targets(cal, [100.0] * 80, "X", fast=12, slow=26, signal=9)
        assert flat and all(v == {} for v in flat.values())
        s = walk(200, 8)
        row = row_of(s)
        got = b.macd_targets([d for d, _ in s], row, "X", fast=12, slow=26, signal=5)
        want = {i: ({"X": 1.0} if macd(row[max(0, i - 399):i + 1], 12, 26, 5).histogram > 0 else {})
                for i in range(26 + 5 - 2, 199)}
        assert got == want
        nine = b.macd_targets([d for d, _ in s], row, "X", fast=12, slow=26, signal=9)
        assert nine != got

    def test_macd_es_causal(self):
        s = walk(300, 3)
        cal, row = [d for d, _ in s], row_of(s)
        base = b.macd_targets(cal, row, "X", fast=12, slow=26, signal=9)
        changed = row[:200] + [p * 3 for p in row[200:]]
        other = b.macd_targets(cal, changed, "X", fast=12, slow=26, signal=9)
        assert all(base[i] == other[i] for i in base if i < 200)

    def test_macd_con_hueco_no_decide_ese_dia(self):
        s = walk(80, 4)
        row = row_of(s)
        row[60] = None
        t = b.macd_targets([d for d, _ in s], row, "X", fast=12, slow=26, signal=9)
        assert 60 not in t and 59 in t

    def test_rsi_estado(self):
        prices = [100 - i for i in range(30)] + [70 + 3 * i for i in range(30)]
        cal = days(len(prices))
        t = b.rsi_targets(cal, [float(p) for p in prices], "X", entry=30, exit=50)
        assert t[29] == {"X": 1.0}  # RSI ~0 tras caer: dentro
        states = [bool(t[i]) for i in sorted(t)]
        assert states[0] is False or states[0] is True
        assert t[len(prices) - 2] == {}  # tras subir fuerte RSI > 50: fuera
        first_out = next(i for i in sorted(t) if i > 29 and not t[i])
        assert all(t[i] for i in range(29, first_out))  # entre medias mantiene

    @staticmethod
    def rsi_reference(row, entry, exit_):
        want, long = {}, False
        for i in range(14, len(row) - 1):
            value = rsi(row[max(0, i - 399):i + 1])
            if value is None:
                continue
            if not long and value < entry:
                long = True
            elif long and value > exit_:
                long = False
            want[i] = {"X": 1.0} if long else {}
        return want

    @pytest.mark.parametrize("entry,exit_", [(45, 55), (30, 50), (40, 41)])
    def test_rsi_igual_a_la_regla_de_referencia(self, entry, exit_):
        s = walk(700, 21, mu=0.0, sd=0.02)
        row = row_of(s)
        got = b.rsi_targets([d for d, _ in s], row, "X", entry=entry, exit=exit_)
        assert got == self.rsi_reference(row, entry, exit_)
        assert min(got) == 14 and max(got) == 698
        assert {bool(v) for v in got.values()} == {True, False}

    def test_rsi_con_hueco_salta_ese_dia_y_sigue(self):
        s = walk(500, 22, sd=0.02)
        row = row_of(s)
        row[20] = None
        t = b.rsi_targets([d for d, _ in s], row, "X", entry=45, exit=55)
        assert 19 in t and 20 not in t and 400 not in t  # el hueco queda dentro de la ventana de 400 sesiones
        assert 420 in t and 498 in t

    def test_rsi_igualdad_con_la_entrada_no_entra(self):
        down = [100.0 - 0.5 * i for i in range(60)]  # RSI exactamente 0
        t = b.rsi_targets(days(60), down, "X", entry=0, exit=50)
        assert t and all(v == {} for v in t.values())

    def test_rsi_valida_y_serie_plana(self):
        with pytest.raises(ValueError, match="^entry debe ser menor que exit$"):
            b.rsi_targets(days(30), [1.0] * 30, "X", entry=50, exit=50)
        assert b.rsi_targets(days(30), [1.0] * 30, "X", entry=30, exit=50) == {}

    def test_rango(self):
        up = [100.0 + i for i in range(300)]
        cal = days(300)
        t = b.range_targets(cal, up, "X", tolerance=0.0)
        assert min(t) == 251 and max(t) == 298 and all(v == {"X": 1.0} for v in t.values())
        dip = up[:290] + [up[289] * 0.97] * 10
        assert b.range_targets(cal, dip, "X", tolerance=0.0)[295] == {}
        assert b.range_targets(cal, dip, "X", tolerance=0.05)[295] == {"X": 1.0}
        assert b.range_targets(cal, dip, "X", tolerance=0.03)[295] == {"X": 1.0}
        assert b.range_targets(cal, dip, "X", tolerance=0.029)[295] == {}

    def test_rango_con_hueco_no_decide(self):
        row = [100.0 + i for i in range(300)]
        row[280] = None
        t = b.range_targets(days(300), row, "X", tolerance=0.0)
        assert 280 not in t and 279 in t and 252 in t
        assert 290 not in t  # la ventana de 252 sesiones aun contiene el hueco

    @pytest.mark.parametrize("tol", [-0.01, 1.0])
    def test_rango_valida(self, tol):
        with pytest.raises(ValueError, match="^tolerance debe estar en \\[0, 1\\)$"):
            b.range_targets(days(300), [1.0] * 300, "X", tolerance=tol)


class TestPlumbing:
    def test_targets_sin_benchmark_es_vacio(self):
        cal = days(300)
        matrix = {"A": [100.0 + i for i in range(300)]}
        for sig in ("sma_cross", "macd", "rsi_reversion", "rango_52s"):
            assert b._targets(sig, b.GRIDS[sig][0], cal, matrix) == {}

    def test_momentum_y_rebalance_ignoran_el_benchmark(self):
        cal = days(400)
        matrix = {"A": [100.0 + i for i in range(400)], "B": [200.0 - i * 0.1 for i in range(400)],
                  b.BENCH: [50.0 + i for i in range(400)]}
        for sig in ("momentum", "rebalance"):
            for tw in b._targets(sig, b.GRIDS[sig][0], cal, matrix).values():
                assert b.BENCH not in tw and tw

    def test_clave_estable(self):
        assert b._key({"b": 1, "a": 2}) == b._key({"a": 2, "b": 1}) == '{"a": 2, "b": 1}'

    def test_sim_returns(self):
        cal = days(50)
        matrix = {"A": [100.0 + i for i in range(50)]}
        assert b._sim_returns(cal, matrix, {}, 0.001) is None
        start, rets = b._sim_returns(cal, matrix, {10: {"A": 1.0}}, 0.0)
        assert start == 10 and len(rets) == 49 - 10
        assert rets[0] == 0.0 and rets[1] == pytest.approx(matrix["A"][12] / matrix["A"][11] - 1)

    def test_sim_returns_ruina_o_serie_corta(self, monkeypatch):
        cal = days(20)
        matrix = {"A": [100.0] * 20}
        monkeypatch.setattr(engine, "_simulate", lambda *a: {"equity": [1.0] * 5 + [0.0] * 15})
        assert b._sim_returns(cal, matrix, {2: {"A": 1.0}}, 0.0) is None
        monkeypatch.setattr(engine, "_simulate", lambda *a: {"equity": [1.0] * 20})
        assert b._sim_returns(cal, matrix, {19: {"A": 1.0}}, 0.0) is None
        assert b._sim_returns(cal, matrix, {18: {"A": 1.0}}, 0.0) == (18, [0.0])

    def test_ruina_solo_se_mira_en_la_exploracion(self, monkeypatch):
        cal = days(20)
        matrix = {"A": [100.0] * 20}
        monkeypatch.setattr(engine, "_simulate", lambda *a: {"equity": [1.0] * 15 + [0.0] * 5})
        start, rets = b._sim_returns(cal, matrix, {2: {"A": 1.0}}, 0.0, 5)
        assert start == 2 and rets[-5:] == [-1.0, 0.0, 0.0, 0.0, 0.0] and len(rets) == 17
        assert b._sim_returns(cal, matrix, {2: {"A": 1.0}}, 0.0, 4) is None
        assert b._sim_returns(cal, matrix, {14: {"A": 1.0}}, 0.0, 5) is None  # sin exploracion tras arrancar
        assert b._sim_returns(cal, matrix, {13: {"A": 1.0}}, 0.0, 5) is not None

    def test_sharpe_por_periodo(self):
        assert b._per_period_sharpe([0.01]) is None
        assert b._per_period_sharpe([0.01, 0.03, 0.02, 0.0]) > 0
        assert b._per_period_sharpe([0.01, 0.03]) is not None


class TestBattery:
    def setup_method(self):
        self.prices, self.bench = universe()

    def run(self, **kw):
        return b.run_battery(self.prices, self.bench, **{**SMALL, **kw})

    def test_estructura_y_contador_global(self):
        out = self.run()
        assert out["metodo"] == "bateria_walk_forward_dsr_v2"
        assert [r["senal"] for r in out["senales"]] == list(b.SIGNALS)
        assert out["pruebas_totales"] == sum(r["walk_forward"]["pruebas"] for r in out["senales"])
        assert out["supuestos"] == {"comision_bps": 5.0, "slippage_bps": 5.0, "version": engine.CostAssumptions().version,
                                    "train": 300, "test": 150, "holdout": 150}
        assert out["cobertura"] == {"sesiones_calendario": 900, "valores": 6,
                                    "sesiones_por_valor": {"min": 900, "max": 900}}
        uneven = {**self.prices, "T0": self.prices["T0"][300:], "T1": self.prices["T1"][100:]}
        cov = b.run_battery(uneven, self.bench, signals=["rebalance"], **SMALL)["cobertura"]
        assert cov["sesiones_por_valor"] == {"min": 600, "max": 900} and cov["valores"] == 6
        assert set(out["no_incluidas"]) == set(b.NOT_INCLUDED)
        assert out["avisos"] == b.BASE_WARNINGS
        for r in out["senales"]:
            assert r["estado"] == "ok" and r["dsr"]["n_trials"] == out["pruebas_totales"]
            assert r["veredicto"] == r["dsr"]["veredicto"]
            assert "oos_retornos" not in r["walk_forward"]
            assert not [k for k in r if k.startswith("_")]
            assert r["rejilla"] == len(b.GRIDS[r["senal"]]) == r["miembros_validos"]
            assert r["descartados"] == []

    def test_varianza_del_dsr_es_la_de_la_union_de_senales(self):
        cal, matrix = engine.build_matrix({**self.prices, b.BENCH: self.bench})
        rate = engine.CostAssumptions().rate
        members = {}
        for sig in ("momentum", "rebalance"):
            row = b._measure_signal(sig, cal, matrix, rate, 300, 150, 150)
            members[sig] = row["_members"]
        union = members["momentum"] + members["rebalance"]

        def svar(xs):
            m = sum(xs) / len(xs)
            return sum((x - m) ** 2 for x in xs) / (len(xs) - 1)

        both = self.run(signals=["momentum", "rebalance"])
        for row in both["senales"]:
            assert row["dsr"]["varianza_sharpes"] == pytest.approx(svar(union))
            assert row["dsr"]["sr0_periodo"] == pytest.approx(
                expected_max_sharpe(both["pruebas_totales"], svar(union)))
        for sig, own in members.items():
            assert svar(union) != pytest.approx(svar(own))
        alone = self.run(signals=["momentum"])["senales"][0]["dsr"]
        assert alone["varianza_sharpes"] == pytest.approx(svar(members["momentum"]))
        assert both["senales"][0]["dsr"]["varianza_sharpes"] != pytest.approx(alone["varianza_sharpes"])

    def test_los_tramos_incluidos_no_dependen_del_sharpe(self, monkeypatch):
        # La mascara de inclusion es explicita (el tramo entro al OOS, motivo None), no que su
        # Sharpe de test este definido: un tramo plano (sharpe_test None) conserva sus fechas
        # para OOS, DSR y benchmark; un tramo sin ganador (motivo declarado) queda fuera.
        cal, matrix = engine.build_matrix({**self.prices, b.BENCH: self.bench})
        full = b._measure_signal("rebalance", cal, matrix, 0.001, 300, 150, 150)
        n = full["sesiones_serie"]
        calls = {}
        p0 = b.GRIDS["rebalance"][0]

        def fake(grid, evaluate, explore, *, train, test, embargo=0):
            calls["explore"] = explore
            return {"ventanas": [{"test": [10, 60], "parametros": dict(p0), "sharpe_test": 1.0, "motivo": None},
                                 {"test": [60, 100], "parametros": dict(p0), "sharpe_test": None, "motivo": None},
                                 {"test": [100, 140], "parametros": None, "sharpe_test": None,
                                  "motivo": "ningun parametro con Sharpe calculable en el train"}],
                    "n_ventanas": 3, "pruebas": 7, "sharpe_is": 1.0, "oos_retornos": [0.001] * 90,
                    "avisos": []}

        monkeypatch.setattr(b, "walk_forward", fake)
        row = b._measure_signal("rebalance", cal, matrix, 0.001, 300, 150, 150)
        common = len(cal) - 1 - n
        assert calls["explore"] == n - 150
        # Rango contiguo: del primer tramo incluido (10) al final de la ultima ventana (140); el
        # tramo saltado [100, 140) deja el capital expuesto y sus dias CUENTAN.
        assert row["_oos_idx"] == [common + 1 + k for k in range(10, 140)]
        assert len(row["_oos"]) == len(row["_oos_idx"]) == 130
        assert any("1 tramo(s) sin seleccion valida" in a for a in row["walk_forward"]["avisos"])
        sims = {}
        for params in b.GRIDS["rebalance"]:
            _, rets = b._sim_returns(cal, matrix, b._targets("rebalance", params, cal, matrix), 0.001, 150)
            sims[b._key(params)] = rets[len(rets) - n:]
        want = [b._per_period_sharpe(sr[10:140]) for sr in sims.values()]
        assert row["_members"] == pytest.approx(want)
        ultima = row["walk_forward"]["ventanas"][2]
        assert ultima["sharpe_test"] is None and ultima["parametros"] is None

    def test_ruina_solo_en_el_holdout_no_descarta_de_extremo_a_extremo(self, monkeypatch):
        real = engine._simulate

        def ruin_from(first_bad):
            def fake(calendar, matrix, targets, rate):
                out = real(calendar, matrix, targets, rate)
                eq = list(out["equity"])
                eq[first_bad:] = [0.0] * (len(eq) - first_bad)
                return {**out, "equity": eq}
            return fake

        n_cal = len(self.bench)
        monkeypatch.setattr(engine, "_simulate", ruin_from(n_cal - 100))  # dentro del holdout de 150
        out = self.run(signals=["rebalance"])["senales"][0]
        assert out["estado"] == "ok" and out["descartados"] == [] and out["miembros_validos"] == 2
        assert max(w["test"][1] for w in out["walk_forward"]["ventanas"]) <= out["sesiones_serie"] - 150
        monkeypatch.setattr(engine, "_simulate", ruin_from(n_cal - 200))  # dentro de la exploracion
        bad = self.run(signals=["rebalance"])["senales"][0]
        assert bad["estado"] == "historia_insuficiente" and bad["miembros_validos"] == 0
        assert [d["motivo"] for d in bad["descartados"]] == ["no llega a operar o ruina"] * 2

    def test_aviso_del_contador_dice_que_los_descartados_no_suman(self):
        text = next(w for w in b.BASE_WARNINGS if w.startswith("El contador de pruebas"))
        assert text == ("El contador de pruebas suma solo las evaluaciones del walk-forward: los miembros de la "
                        "rejilla descartados antes (no operan, ruina en exploracion o parametros no validos) "
                        "no suman, y quedan listados en 'descartados'.")
        assert text in self.run(signals=["rebalance"])["avisos"]

    def test_aviso_de_trayectoria_continua_y_etiqueta_historica(self):
        text = next(w for w in b.BASE_WARNINGS if w.startswith("Trayectoria OOS continua"))
        assert "NO_VERIFICADAS" in text and "no desplegable" in text
        assert text in self.run(signals=["rebalance"])["avisos"]

    def test_holdout_no_se_usa(self):
        out = self.run()
        for r in out["senales"]:
            n = r["sesiones_serie"]
            assert max(w["test"][1] for w in r["walk_forward"]["ventanas"]) <= n - 150

    def test_benchmark_sobre_los_mismos_dias_oos(self):
        out = self.run(signals=["rebalance"], test=100, holdout=250)
        row = out["senales"][0]
        cal = [d for d, _ in self.bench]
        eq = engine._benchmark_equity(cal, self.bench, 0)
        ret = [y / x - 1 for x, y in zip(eq, eq[1:], strict=False)]
        start = engine.month_end_indices(cal)[0]  # el rebalanceo arranca en el primer fin de mes
        n = row["sesiones_serie"]
        offset = len(cal) - 1 - n  # indice de retorno (0-based) del primer retorno de la serie
        wf = row["walk_forward"]
        inc = [rec for rec in wf["ventanas"] if rec["motivo"] is None]
        idx = [offset + k for k in range(inc[0]["test"][0], wf["ventanas"][-1]["test"][1])]
        assert start >= 0 and row["benchmark_sharpe_oos"] == pytest.approx(annual_sharpe([ret[i] for i in idx]))
        assert row["benchmark_dias_pareados"] == len(idx)  # benchmark diario: todo observado
        # Todo pareado: la estrategia pareada es el Sharpe del OOS completo.
        assert row["estrategia_sharpe_oos_pareada"] == pytest.approx(wf["sharpe_oos"])

    def test_medir_mas_senales_baja_el_dsr(self):
        alone = self.run(signals=["rebalance"])["senales"][0]["dsr"]
        every = next(r for r in self.run()["senales"] if r["senal"] == "rebalance")["dsr"]
        assert every["n_trials"] > alone["n_trials"] and every["dsr"] < alone["dsr"]

    def test_historia_insuficiente(self):
        out = self.run(train=900, test=900)
        for r in out["senales"]:
            assert r["estado"] == "historia_insuficiente" and r["dsr"] is None
            assert r["veredicto"] == "no_calculable" and r["benchmark_sharpe_oos"] is None
        assert out["pruebas_totales"] == 0
        short = b.run_battery(self.prices, self.bench, train=300, test=150, holdout=2000)
        assert all(r["estado"] == "historia_insuficiente" for r in short["senales"])

    def test_serie_justo_igual_al_holdout_no_basta(self, monkeypatch):
        monkeypatch.setattr(b, "GRIDS", {**b.GRIDS, "momentum": [{"top_n": 5}]})
        row = self.run(signals=["momentum"])["senales"][0]
        n = row["sesiones_serie"]
        exact = self.run(signals=["momentum"], holdout=n)["senales"][0]
        assert exact["estado"] == "historia_insuficiente" and exact["walk_forward"] is None
        edge = self.run(signals=["momentum"], holdout=n - 1)["senales"][0]
        assert edge["estado"] == "historia_insuficiente" and edge["walk_forward"] is None
        edge = self.run(signals=["momentum"], holdout=n - 2)["senales"][0]
        assert edge["walk_forward"]["n_ventanas"] == 0 and edge["estado"] == "historia_insuficiente"
        assert self.run(signals=["momentum"], holdout=n - 500)["senales"][0]["estado"] == "ok"

    def test_sin_benchmark(self):
        out = b.run_battery(self.prices, [], signals=["sma_cross", "momentum"], **SMALL)
        sma, mom = out["senales"]
        assert sma["estado"] == "historia_insuficiente" and sma["miembros_validos"] == 0
        assert len(sma["descartados"]) == 3
        assert sma["descartados"][0] == {"parametros": {"fast": 20, "slow": 50}, "motivo": "no llega a operar o ruina"}
        assert all(d["motivo"] == "no llega a operar o ruina" for d in sma["descartados"])
        assert mom["estado"] == "ok" and mom["benchmark_sharpe_oos"] is None

    def test_parametros_no_validos_se_declaran(self, monkeypatch):
        monkeypatch.setattr(b, "GRIDS", {**b.GRIDS, "momentum": [{"top_n": 0}, {"top_n": 5}]})
        row = self.run(signals=["momentum"])["senales"][0]
        assert row["miembros_validos"] == 1 and row["rejilla"] == 2
        assert row["descartados"][0]["parametros"] == {"top_n": 0}
        assert row["descartados"][0]["motivo"].startswith("parametros no validos: ")

    def test_validacion_de_entrada(self):
        with pytest.raises(ValueError, match="^Senal desconocida: zzz$"):
            self.run(signals=["momentum", "zzz"])
        with pytest.raises(ValueError, match="^Datos insuficientes para medir$"):
            b.run_battery({}, [], **SMALL)
        with pytest.raises(ValueError, match="^Datos insuficientes para medir$"):
            b.run_battery({"A": walk(2, 1)}, walk(2, 1), **SMALL)

    def test_tres_sesiones_es_el_minimo(self):
        for n in (3, 4):
            out = b.run_battery({"A": walk(n, 1)}, walk(n, 2), **SMALL)
            assert all(r["estado"] == "historia_insuficiente" for r in out["senales"])
            assert out["cobertura"]["sesiones_calendario"] == n

    def test_sin_universo_solo_benchmark(self):
        out = b.run_battery({}, self.bench, signals=["sma_cross"], **SMALL)
        assert out["cobertura"]["valores"] == 0 and out["cobertura"]["sesiones_por_valor"] is None

    def test_el_benchmark_del_universo_no_se_duplica(self):
        prices = {**self.prices, b.BENCH: walk(900, 5)}
        out = b.run_battery(prices, self.bench, **SMALL)
        assert out["cobertura"]["valores"] == 6

    def test_costes_editables_cambian_el_resultado(self):
        free = self.run(signals=["rebalance"], costs=engine.CostAssumptions(0, 0))
        dear = self.run(signals=["rebalance"], costs=engine.CostAssumptions(100, 100))
        assert free["supuestos"]["comision_bps"] == 0 and dear["supuestos"]["slippage_bps"] == 100
        assert free["senales"][0]["walk_forward"]["sharpe_oos"] > dear["senales"][0]["walk_forward"]["sharpe_oos"]

    @staticmethod
    def _matriz_ab():
        rets = {"A": [0.02, 0.01] * 10 + [-0.04, -0.03] * 10 + [0.05, -0.03] * 10 + [0.01] * 5,
                "B": [-0.02, -0.01] * 10 + [0.04, 0.03] * 10 + [-0.03, 0.05] * 10 + [0.01] * 5}
        matrix = {}
        for ticker, rs in rets.items():
            path = [100.0]
            for r in rs:
                path.append(path[-1] * (1 + r))
            matrix[ticker] = path
        return days(66), matrix

    def _mide_ab(self, monkeypatch, rate, rets_a=None):
        cal, matrix = self._matriz_ab()
        if rets_a is not None:
            path = [100.0]
            for r in rets_a:
                path.append(path[-1] * (1 + r))
            matrix["A"] = path
        monkeypatch.setattr(b, "GRIDS", {"synthetic": [{"ticker": "A"}, {"ticker": "B"}]})
        monkeypatch.setattr(b, "_targets", lambda signal, p, *rest: {0: {p["ticker"]: 1.0}})
        return b._measure_signal("synthetic", cal, matrix, rate, 20, 20, 5)

    def test_transicion_continua_al_proximo_cierre(self, monkeypatch):
        # A gana el train 1 y B el train 2; con ejecucion al proximo cierre, el primer retorno
        # del segundo tramo lo devenga A (aun en cartera), no la trayectoria precalentada de B.
        row = self._mide_ab(monkeypatch, 0.0)
        assert [f["parametros"]["ticker"] for f in row["walk_forward"]["ventanas"]] == ["A", "B"]
        assert row["_oos_idx"][20] == 41
        assert row["_oos"][0] == pytest.approx(0.0)    # arranque: caja hasta la primera ejecucion
        assert row["_oos"][20] == pytest.approx(0.05)  # el dia del cambio lo devenga A
        assert row["_oos"][21] == pytest.approx(0.05)  # desde el cierre siguiente, B

    def test_la_transicion_cobra_los_costes_del_cambio(self, monkeypatch):
        row = self._mide_ab(monkeypatch, 0.001)
        assert row["_oos"][0] == pytest.approx(-0.001)               # coste de la compra inicial
        assert row["_oos"][20] == pytest.approx(1.05 * (1 - 0.002) - 1)  # salto de A menos el traspaso

    def test_ganador_repetido_conserva_senal_real_en_el_borde(self, monkeypatch):
        # Unico miembro (siempre ganador) con salida REAL en el dia del borde (40): la salida se
        # ejecuta al proximo cierre pagando su coste y el salto posterior queda fuera de la cartera.
        cal = days(66)
        rets = [0.01 if k % 2 == 0 else -0.01 for k in range(65)]
        rets[40] = 0.0  # movimiento 40 -> 41 plano: la salida se cobra ese dia
        rets[41] = 1.0  # movimiento 41 -> 42: +100 % ya fuera de la cartera
        rets[42:] = [0.0] * (65 - 42)
        path = [100.0]
        for r in rets:
            path.append(path[-1] * (1 + r))
        matrix = {"X": path}
        monkeypatch.setattr(b, "GRIDS", {"synthetic": [{"ticker": "X"}]})
        monkeypatch.setattr(b, "_targets", lambda signal, p, *rest: {0: {"X": 1.0}, 40: {}})
        row = b._measure_signal("synthetic", cal, matrix, 0.001, 20, 20, 5)
        assert row["_oos"][20] == pytest.approx(-0.001)  # coste de la salida en el dia del borde
        assert row["_oos"][21] == pytest.approx(0.0)    # ya en caja: el salto +100 % no se devenga

    def test_ganador_repetido_sin_senal_en_el_borde_no_rebalancea(self, monkeypatch):
        # Mismo ganador y SIN senal en el dia del borde: no hay rebalanceo artificial, la posicion
        # derrapa y devenga el movimiento integro sin coste alguno.
        cal = days(66)
        path = [100.0]
        for t in range(1, 66):
            path.append(path[-1] * (1.05 if t == 41 else 1.0))
        matrix = {"X": path}
        monkeypatch.setattr(b, "GRIDS", {"synthetic": [{"ticker": "X"}]})
        monkeypatch.setattr(b, "_targets", lambda signal, p, *rest: {0: {"X": 1.0}})
        row = b._measure_signal("synthetic", cal, matrix, 0.001, 20, 20, 5)
        assert row["_oos"][20] == pytest.approx(0.05)  # +5 % integro: cero coste en el borde

    def test_tramo_saltado_con_capital_expuesto_cuenta_en_el_oos(self, monkeypatch):
        # Unico miembro; el segundo train queda plano (sin Sharpe: tramo sin seleccion valida) y
        # su test pierde un 5 % diario. Politica explicita: el capital sigue expuesto y esos dias
        # CUENTAN en el OOS (declarado en avisos); no se esconden las perdidas.
        cal = days(66)
        rets = [0.02, 0.01] * 10 + [0.0] * 20 + [-0.05] * 20 + [0.01] * 5
        path = [100.0]
        for r in rets:
            path.append(path[-1] * (1 + r))
        monkeypatch.setattr(b, "GRIDS", {"synthetic": [{"ticker": "X"}]})
        monkeypatch.setattr(b, "_targets", lambda signal, p, *rest: {0: {"X": 1.0}})
        row = b._measure_signal("synthetic", cal, {"X": path}, 0.0, 20, 20, 5)
        ventanas = row["walk_forward"]["ventanas"]
        assert ventanas[1]["parametros"] is None and ventanas[1]["motivo"] is not None
        assert row["_oos_idx"] == list(range(21, 61))
        assert len(row["_oos"]) == 40
        assert row["_oos"][20] == pytest.approx(-0.05)  # perdida del tramo saltado, no escondida
        assert any("sin seleccion valida" in a and "SI entran" in a
                   for a in row["walk_forward"]["avisos"])

    def test_aviso_de_brecha_se_regenera_con_la_cifra_final(self, monkeypatch):
        # El aviso de brecha IS/OOS debe llevar la cifra de la trayectoria continua final, no la
        # obsoleta de la concatenacion precalentada interna del walk-forward.
        cal, matrix = engine.build_matrix({**self.prices, b.BENCH: self.bench})
        p0 = b.GRIDS["rebalance"][0]

        def fake(grid, evaluate, explore, *, train, test, embargo=0):
            return {"ventanas": [{"test": [10, 60], "parametros": dict(p0), "sharpe_test": 9.99,
                                  "motivo": None}],
                    "n_ventanas": 1, "pruebas": 2, "sharpe_is": 10.0,
                    "oos_retornos": [0.001] * 50,
                    "avisos": ["Brecha grande entre Sharpe dentro y fuera de muestra (9.99): "
                               "posible sobreajuste."]}

        monkeypatch.setattr(b, "walk_forward", fake)
        row = b._measure_signal("rebalance", cal, matrix, 0.001, 300, 150, 150)
        avisos = row["walk_forward"]["avisos"]
        assert not any("9.99" in a for a in avisos)
        brecha = row["walk_forward"]["brecha"]
        esperados = ([f"Brecha grande entre Sharpe dentro y fuera de muestra ({brecha:.2f}): "
                      "posible sobreajuste."] if brecha is not None and brecha > GAP_WARN else [])
        assert [a for a in avisos if a.startswith("Brecha grande")] == esperados

    def test_benchmark_solo_empareja_fechas_observadas(self, monkeypatch):
        # Benchmark con huecos (falta 1 de cada 3 dias): su Sharpe OOS solo usa movimientos con
        # observacion real en ambos extremos; los dias de precio arrastrado no cuentan como dato.
        cal = days(66)
        path, p = [100.0], 100.0
        for i in range(1, 66):
            p *= 1 + (0.002 if i % 2 == 0 else 0.0005)
            path.append(p)
        prices = {"A": list(zip(cal, path, strict=True))}
        bench = [(d, 100.0 + i) for i, d in enumerate(cal) if i % 3 != 1]
        monkeypatch.setattr(b, "SIGNALS", ("synthetic",))
        monkeypatch.setattr(b, "GRIDS", {"synthetic": [{"ticker": "A"}]})
        monkeypatch.setattr(b, "_targets", lambda signal, p_, *rest: {0: {"A": 1.0}})
        row = b.run_battery(prices, bench, train=20, test=20, holdout=5,
                            signals=["synthetic"], costs=engine.CostAssumptions(0, 0))["senales"][0]
        observado = {d for d, _ in bench}
        pareados = [i for i in range(21, 61) if cal[i - 1] in observado and cal[i] in observado]
        assert row["benchmark_dias_pareados"] == len(pareados) < 40
        assert row["benchmark_sharpe_oos"] == pytest.approx(
            annual_sharpe([(100.0 + i) / (100.0 + i - 1) - 1 for i in pareados]))
        # La estrategia se mide sobre los MISMOS dias pareados: compra al cierre de 21 y mantiene.
        ret_estrategia = [0.0 if i == 21 else path[i] / path[i - 1] - 1 for i in pareados]
        assert row["estrategia_sharpe_oos_pareada"] == pytest.approx(annual_sharpe(ret_estrategia))

    def test_benchmark_que_empieza_tarde_compara_desde_sus_fechas_reales(self, monkeypatch):
        # El benchmark empieza a mitad del calendario: ya no se exige cotizacion en el primer dia;
        # se comparan los movimientos con ambos extremos observados a partir de su primer dato.
        cal = days(66)
        path, p = [100.0], 100.0
        for i in range(1, 66):
            p *= 1 + (0.002 if i % 2 == 0 else 0.0005)
            path.append(p)
        prices = {"A": list(zip(cal, path, strict=True))}
        bench = [(d, 100.0 + 0.3 * i) for i, d in enumerate(cal) if i >= 30]
        monkeypatch.setattr(b, "SIGNALS", ("synthetic",))
        monkeypatch.setattr(b, "GRIDS", {"synthetic": [{"ticker": "A"}]})
        monkeypatch.setattr(b, "_targets", lambda signal, p_, *rest: {0: {"A": 1.0}})
        row = b.run_battery(prices, bench, train=20, test=20, holdout=5,
                            signals=["synthetic"], costs=engine.CostAssumptions(0, 0))["senales"][0]
        pareados = list(range(31, 61))  # movimientos con ambos extremos >= dia 30
        assert row["benchmark_dias_pareados"] == len(pareados)
        assert row["benchmark_sharpe_oos"] == pytest.approx(
            annual_sharpe([(100.0 + 0.3 * i) / (100.0 + 0.3 * (i - 1)) - 1 for i in pareados]))
        assert row["estrategia_sharpe_oos_pareada"] is not None
        sin_benchmark = b.run_battery(prices, [], train=20, test=20, holdout=5,
                                      signals=["synthetic"], costs=engine.CostAssumptions(0, 0))["senales"][0]
        assert sin_benchmark["benchmark_sharpe_oos"] is None
        assert sin_benchmark["benchmark_dias_pareados"] is None
        assert sin_benchmark["estrategia_sharpe_oos_pareada"] is None

    def test_comparacion_pareada_es_de_ambos_lados_o_ninguno(self, monkeypatch):
        # Benchmark plano: su Sharpe no es calculable -> tampoco se muestra el de la estrategia
        # (nada de comparaciones de un solo lado); la cobertura pareada queda declarada.
        cal = days(66)
        path, p = [100.0], 100.0
        for i in range(1, 66):
            p *= 1 + (0.002 if i % 2 == 0 else 0.0005)
            path.append(p)
        prices = {"A": list(zip(cal, path, strict=True))}
        bench = [(d, 100.0) for d in cal]  # plano: varianza nula
        monkeypatch.setattr(b, "SIGNALS", ("synthetic",))
        monkeypatch.setattr(b, "GRIDS", {"synthetic": [{"ticker": "A"}]})
        monkeypatch.setattr(b, "_targets", lambda signal, p_, *rest: {0: {"A": 1.0}})
        row = b.run_battery(prices, bench, train=20, test=20, holdout=5,
                            signals=["synthetic"], costs=engine.CostAssumptions(0, 0))["senales"][0]
        assert row["benchmark_dias_pareados"] == 40
        assert row["benchmark_sharpe_oos"] is None
        assert row["estrategia_sharpe_oos_pareada"] is None
        assert row["dsr"]["n_obs"] == 40  # el DSR conserva el OOS completo

    def test_estrategia_plana_en_los_dias_pareados_tampoco_compara(self, monkeypatch):
        # Direccion contraria: la estrategia queda plana en los dias pareados (train con varianza
        # para seleccionar, tests planos); el benchmark si tiene Sharpe: ninguno se muestra.
        cal = days(66)
        rets = [0.01 if k % 2 == 0 else -0.01 for k in range(65)]
        rets[20:] = [0.0] * 45  # los dos tests (y el train 2) planos
        path = [100.0]
        for r in rets:
            path.append(path[-1] * (1 + r))
        prices = {"A": list(zip(cal, path, strict=True))}
        bench = [(d, 100.0 + 0.3 * i) for i, d in enumerate(cal)]
        monkeypatch.setattr(b, "SIGNALS", ("synthetic",))
        monkeypatch.setattr(b, "GRIDS", {"synthetic": [{"ticker": "A"}]})
        monkeypatch.setattr(b, "_targets", lambda signal, p_, *rest: {0: {"A": 1.0}})
        row = b.run_battery(prices, bench, train=20, test=20, holdout=5,
                            signals=["synthetic"], costs=engine.CostAssumptions(0, 0))["senales"][0]
        assert row["benchmark_dias_pareados"] == 40
        assert row["benchmark_sharpe_oos"] is None
        assert row["estrategia_sharpe_oos_pareada"] is None

    def test_tramo_plano_conserva_las_fechas_del_oos_y_el_benchmark(self, monkeypatch):
        # El test de A en la ventana 1 es plano (sharpe_test no definido): el tramo sigue
        # incluido y las fechas del OOS y del benchmark cubren exactamente los mismos dias.
        row = self._mide_ab(monkeypatch, 0.0,
                            rets_a=[0.02, 0.01] * 10 + [0.0] * 20 + [0.05, -0.03] * 10 + [0.01] * 5)
        assert [f["parametros"]["ticker"] for f in row["walk_forward"]["ventanas"]] == ["A", "B"]
        assert len(row["_oos"]) == len(row["_oos_idx"]) == 40
        assert row["_oos_idx"][20] == 41

    def test_ruido_no_pasa_el_dsr(self):
        out = self.run()
        assert all(math.isfinite(r["dsr"]["dsr"]) for r in out["senales"])
        assert sum(r["veredicto"] == "sin_senal_de_overfitting_detectada" for r in out["senales"]) <= 1
