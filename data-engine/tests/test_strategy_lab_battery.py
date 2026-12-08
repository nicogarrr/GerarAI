"""Bateria del Laboratorio: reglas tecnicas causales, descarte declarado, contador global y DSR. Series sinteticas."""

from __future__ import annotations

import math
import random
from datetime import date, timedelta

import pytest

from app.services import strategy_lab_battery as b
from app.services import strategy_lab_engine as engine
from app.services.strategy_lab_overfitting import expected_max_sharpe
from app.services.strategy_lab_validation import annual_sharpe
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
        assert out["metodo"] == "bateria_walk_forward_dsr_v1"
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

    def test_tramos_sin_sharpe_de_test_no_entran_en_oos_ni_miembros(self, monkeypatch):
        cal, matrix = engine.build_matrix({**self.prices, b.BENCH: self.bench})
        full = b._measure_signal("rebalance", cal, matrix, 0.001, 300, 150, 150)
        n = full["sesiones_serie"]
        calls = {}

        def fake(grid, evaluate, explore, *, train, test):
            calls["explore"] = explore
            return {"ventanas": [{"test": [10, 60], "sharpe_test": 1.0}, {"test": [60, 100], "sharpe_test": None},
                                 {"test": [100, 140], "sharpe_test": 0.5}],
                    "n_ventanas": 3, "pruebas": 7, "oos_retornos": [0.001] * 90}

        monkeypatch.setattr(b, "walk_forward", fake)
        row = b._measure_signal("rebalance", cal, matrix, 0.001, 300, 150, 150)
        common = len(cal) - 1 - n
        assert calls["explore"] == n - 150
        assert row["_oos_idx"] == [common + 1 + k for k in list(range(10, 60)) + list(range(100, 140))]
        sims = {}
        for params in b.GRIDS["rebalance"]:
            _, rets = b._sim_returns(cal, matrix, b._targets("rebalance", params, cal, matrix), 0.001, 150)
            sims[b._key(params)] = rets[len(rets) - n:]
        want = [b._per_period_sharpe(sr[10:60] + sr[100:140]) for sr in sims.values()]
        assert row["_members"] == pytest.approx(want)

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
        text = b.BASE_WARNINGS[-1]
        assert text == ("El contador de pruebas suma solo las evaluaciones del walk-forward: los miembros de la "
                        "rejilla descartados antes (no operan, ruina en exploracion o parametros no validos) "
                        "no suman, y quedan listados en 'descartados'.")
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
        idx = [offset + k for rec in wf["ventanas"] if rec["sharpe_test"] is not None
               for k in range(*rec["test"])]
        assert start >= 0 and row["benchmark_sharpe_oos"] == pytest.approx(annual_sharpe([ret[i] for i in idx]))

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

    def test_ruido_no_pasa_el_dsr(self):
        out = self.run()
        assert all(math.isfinite(r["dsr"]["dsr"]) for r in out["senales"])
        assert sum(r["veredicto"] == "sin_senal_de_overfitting_detectada" for r in out["senales"]) <= 1
