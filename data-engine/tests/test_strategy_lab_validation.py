"""Validacion fuera de muestra: ventanas, holdout, registro y walk-forward.

Evaluadores sinteticos; sin datos reales ni BD.
"""

from __future__ import annotations

import math
import random

import pytest

from app.services import strategy_lab_validation as v


class TestSharpe:
    def test_valor_exacto(self):
        r = [0.01, -0.01] * 15
        assert v.annual_sharpe(r) == pytest.approx(0.0, abs=1e-12) or v.annual_sharpe(r) is None
        r2 = [0.02, 0.0] * 15
        assert v.annual_sharpe(r2) == pytest.approx(1.0 / 1.0 * math.sqrt(252))

    def test_corta_o_constante_es_none(self):
        assert v.annual_sharpe([0.01] * (v.MIN_SESSIONS - 1)) is None
        assert v.annual_sharpe([0.01] * v.MIN_SESSIONS) is None
        assert v.annual_sharpe([]) is None

    def test_exactamente_min_sessions_se_calcula(self):
        assert v.annual_sharpe([0.01, 0.03] * (v.MIN_SESSIONS // 2)) is not None


class TestWindows:
    def test_sin_solape_y_contiguas(self):
        w = v.walk_forward_windows(10, train=4, test=2)
        assert w == [(0, 4, 4, 6), (2, 6, 6, 8), (4, 8, 8, 10)]
        tests = [(s0, s1) for _, _, s0, s1 in w]
        assert all(a[1] == b[0] for a, b in zip(tests, tests[1:], strict=False))
        assert all(t1 == s0 for _, t1, s0, _ in w)

    def test_fronteras(self):
        assert v.walk_forward_windows(6, train=4, test=2) == [(0, 4, 4, 6)]
        assert v.walk_forward_windows(5, train=4, test=2) == []
        assert v.walk_forward_windows(0, train=1, test=1) == []

    @pytest.mark.parametrize("kw", [{"train": 0, "test": 1}, {"train": 1, "test": 0}])
    def test_valida(self, kw):
        with pytest.raises(ValueError, match="^train y test deben ser >= 1$"):
            v.walk_forward_windows(10, **kw)

    def test_por_defecto_5_y_1_anos(self):
        w = v.walk_forward_windows(1260 + 252 * 2)
        assert len(w) == 2 and w[0] == (0, 1260, 1260, 1512) and w[1][0] == 252


class TestHoldout:
    def test_ultimos_n(self):
        assert v.split_holdout(1000, 504) == (496, 1000)
        assert v.split_holdout(1000) == (496, 1000)
        assert v.split_holdout(2, 1) == (1, 2)

    @pytest.mark.parametrize("args", [(10, 0), (10, 10), (10, 11)])
    def test_valida(self, args):
        with pytest.raises(ValueError, match="^El holdout debe tener"):
            v.split_holdout(*args)

    def test_se_destapa_una_sola_vez(self):
        led = v.HoldoutLedger()
        assert not led.is_revealed("k")
        led.reveal("k")
        assert led.is_revealed("k") and not led.is_revealed("otra")
        with pytest.raises(v.HoldoutAlreadyRevealed):
            led.reveal("k")
        led.reveal("otra")


def noisy(seed, n, drift=0.0):
    rng = random.Random(seed)
    return [drift + rng.gauss(0, 0.01) for _ in range(n)]


class TestWalkForward:
    def test_elige_con_el_train_y_evalua_en_el_test(self):
        n = 400
        series = {"a": [0.002 if i % 2 else 0.001 for i in range(n)],
                  "b": [0.0 + (0.001 if i % 3 else -0.001) for i in range(n)]}
        calls = []

        def ev(params, lo, hi):
            calls.append((params["k"], lo, hi))
            return series[params["k"]][lo:hi]

        out = v.walk_forward([{"k": "b"}, {"k": "a"}], ev, n, train=100, test=50)
        assert out["n_ventanas"] == 6 and out["pruebas"] == 6 * 3
        assert all(r["parametros"] == {"k": "a"} for r in out["ventanas"])
        assert out["sesiones_oos"] == 300 and len(out["oos_retornos"]) == 300
        # el test solo se evalua con el parametro elegido y despues del train
        test_calls = [c for c in calls if c[2] - c[1] == 50]
        assert len(test_calls) == 6 and all(c[0] == "a" for c in test_calls)
        for r in out["ventanas"]:
            assert r["train"][1] == r["test"][0] and r["motivo"] is None

    def test_empate_gana_el_primero_de_la_rejilla(self):
        n = 120
        same = noisy(1, n)

        def ev(params, lo, hi):
            return same[lo:hi]

        out = v.walk_forward([{"k": 1}, {"k": 2}], ev, n, train=60, test=30)
        assert all(r["parametros"] == {"k": 1} for r in out["ventanas"])

    def test_sin_sharpe_calculable_en_train_se_declara(self):
        out = v.walk_forward([{"k": 1}], lambda p, lo, hi: [0.0] * (hi - lo), 100, train=50, test=25)
        assert out["n_ventanas"] == 2 and out["pruebas"] == 2
        assert all(r["parametros"] is None and "Sharpe calculable" in r["motivo"] for r in out["ventanas"])
        assert out["sharpe_is"] is None and out["sharpe_oos"] is None and out["brecha"] is None
        assert out["sesiones_oos"] == 0

    def test_historia_insuficiente(self):
        out = v.walk_forward([{"k": 1}], lambda p, lo, hi: [], 10, train=50, test=25)
        assert out["n_ventanas"] == 0 and out["pruebas"] == 0
        assert "Historia insuficiente para una ventana train + test." in out["avisos"]

    def test_rejilla_vacia(self):
        with pytest.raises(ValueError, match="^La rejilla de parametros no puede estar vacia$"):
            v.walk_forward([], lambda p, lo, hi: [], 100)

    def test_ruido_puro_da_brecha_y_aviso(self):
        n = 1500
        grid = [{"seed": s} for s in range(60)]
        data = {s: noisy(s, n) for s in range(60)}

        def ev(params, lo, hi):
            return data[params["seed"]][lo:hi]

        out = v.walk_forward(grid, ev, n, train=250, test=250)
        assert out["pruebas"] == out["n_ventanas"] * 61
        assert out["sharpe_is"] > 1.0                    # el mejor de 60 en train parece bueno por azar
        assert abs(out["sharpe_oos"]) < out["sharpe_is"]
        assert out["brecha"] == pytest.approx(out["sharpe_is"] - out["sharpe_oos"])
        assert out["brecha"] > v.GAP_WARN
        assert any("Brecha grande" in a and f"{out['brecha']:.2f}" in a for a in out["avisos"])

    def test_sin_brecha_no_hay_aviso_de_brecha(self):
        n = 400
        data = [0.001 * (1 + (i % 5) / 5) for i in range(n)]
        out = v.walk_forward([{"k": 1}], lambda p, lo, hi: data[lo:hi], n, train=100, test=100)
        assert out["brecha"] is not None and out["brecha"] <= v.GAP_WARN
        assert out["avisos"] == ["Los umbrales de brecha son constantes sin calibrar con datos."]

    def test_oos_solo_usa_datos_del_test(self):
        n = 300
        data = list(range(n))

        def ev(params, lo, hi):
            return [d * 1e-6 for d in data[lo:hi]]

        out = v.walk_forward([{"k": 1}], ev, n, train=100, test=100)
        assert out["oos_retornos"] == [d * 1e-6 for d in range(100, 300)]


class TestSalidaExacta:
    def test_registro_con_parametro_elegido(self):
        data = [0.001 * (1 + (i % 5) / 5) for i in range(200)]
        out = v.walk_forward([{"k": 1}], lambda p, lo, hi: data[lo:hi], 200, train=100, test=100)
        rec = out["ventanas"][0]
        assert set(rec) == {"train", "test", "parametros", "sharpe_train", "sharpe_test", "motivo"}
        assert rec["train"] == [0, 100] and rec["test"] == [100, 200] and rec["parametros"] == {"k": 1}
        assert rec["sharpe_train"] == pytest.approx(v.annual_sharpe(data[:100]))
        assert rec["sharpe_test"] == pytest.approx(v.annual_sharpe(data[100:200]))
        assert rec["motivo"] is None
        assert set(out) == {"ventanas", "n_ventanas", "pruebas", "sharpe_is", "sharpe_oos", "brecha",
                            "sesiones_oos", "oos_retornos", "avisos"}

    def test_registro_sin_parametro_calculable(self):
        out = v.walk_forward([{"k": 1}], lambda p, lo, hi: [0.0] * (hi - lo), 75, train=50, test=25)
        assert out["ventanas"] == [{"train": [0, 50], "test": [50, 75], "parametros": None, "sharpe_train": None,
                                    "sharpe_test": None,
                                    "motivo": "ningun parametro con Sharpe calculable en el train"}]

    def test_brecha_none_si_solo_uno_de_los_dos_sharpe_existe(self):
        def ev(params, lo, hi):
            return [0.001 * (1 + (i % 5) / 5) for i in range(lo, hi)] if lo < 50 else [0.0] * (hi - lo)

        out = v.walk_forward([{"k": 1}], ev, 75, train=50, test=25)
        assert out["sharpe_is"] is not None and out["sharpe_oos"] is None and out["brecha"] is None

    def test_brecha_exactamente_en_el_umbral_no_avisa(self, monkeypatch):
        n = 400
        grid = [{"seed": s} for s in range(30)]
        data = {s: noisy(s, n) for s in range(30)}

        def ev(params, lo, hi):
            return data[params["seed"]][lo:hi]

        base = v.walk_forward(grid, ev, n, train=200, test=200)
        monkeypatch.setattr(v, "GAP_WARN", base["brecha"])
        again = v.walk_forward(grid, ev, n, train=200, test=200)
        assert again["avisos"] == ["Los umbrales de brecha son constantes sin calibrar con datos."]

    def test_el_error_del_holdout_lleva_la_clave(self):
        led = v.HoldoutLedger()
        led.reveal("estrategia-x")
        with pytest.raises(v.HoldoutAlreadyRevealed) as exc:
            led.reveal("estrategia-x")
        assert exc.value.args == ("estrategia-x",)
