"""Contador de pruebas y DSR: formulas contra calculo a mano y contra las cifras de la auditoria.

Series sinteticas; sin BD ni datos reales.
"""

from __future__ import annotations

import math
import random
from statistics import NormalDist

import pytest

from app.services import strategy_lab_overfitting as o


def noise(seed, n, mu=0.0, sd=0.01):
    rng = random.Random(seed)
    return [mu + rng.gauss(0, sd) for _ in range(n)]


def per_period_sharpe(r):
    mean = sum(r) / len(r)
    sd = math.sqrt(sum((x - mean) ** 2 for x in r) / len(r))
    return mean / sd


class TestTrialCounter:
    def test_cuenta_por_familia_y_total(self):
        c = o.TrialCounter()
        assert c.count("momentum") == 0 and c.total == 0
        assert c.add("momentum") == 1
        assert c.add("momentum", 5) == 6
        c.add("sma", 2)
        assert (c.count("momentum"), c.count("sma"), c.count("otra"), c.total) == (6, 2, 0, 8)

    @pytest.mark.parametrize("family,n", [("", 1), ("x", 0), ("x", -1), ("x", 1.5), ("x", True)])
    def test_valida(self, family, n):
        with pytest.raises(ValueError, match="^family no puede estar vacia y n debe ser un entero >= 1$"):
            o.TrialCounter().add(family, n)


class TestExpectedMax:
    T = 5265 / 252

    @pytest.mark.parametrize("n,expected", [(10, 0.3445), (100, 0.5536), (1000, 0.7121)])
    def test_cifras_reproducidas_por_la_auditoria(self, n, expected):
        assert o.expected_max_sharpe(n, 1 / self.T) == pytest.approx(expected, abs=5e-5)

    @pytest.mark.parametrize("t,n,expected", [(15.9, 100, 0.6346), (13.9, 100, 0.6788)])
    def test_con_el_t_del_tramo_oos(self, t, n, expected):
        assert o.expected_max_sharpe(n, 1 / t) == pytest.approx(expected, abs=5e-5)

    def test_una_prueba_es_cero_y_crece_con_n_y_con_la_varianza(self):
        assert o.expected_max_sharpe(1, 5.0) == 0.0
        vals = [o.expected_max_sharpe(n, 0.04) for n in (2, 3, 10, 100)]
        assert vals == sorted(vals) and vals[0] > 0
        assert o.expected_max_sharpe(10, 0.0) == 0.0
        assert o.expected_max_sharpe(10, 0.16) == pytest.approx(2 * o.expected_max_sharpe(10, 0.04))

    def test_formula_exacta_n_2(self):
        nd = NormalDist()
        g = 0.5772156649015329
        expected = 0.1 * ((1 - g) * nd.inv_cdf(0.5) + g * nd.inv_cdf(1 - 1 / (2 * math.e)))
        assert o.expected_max_sharpe(2, 0.01) == pytest.approx(expected)

    @pytest.mark.parametrize("n,var", [(0, 1.0), (-1, 1.0), (1.5, 1.0), (True, 1.0)])
    def test_valida_n(self, n, var):
        with pytest.raises(ValueError, match="^n_trials debe ser un entero >= 1$"):
            o.expected_max_sharpe(n, var)

    @pytest.mark.parametrize("var", [-0.1, float("nan"), float("inf")])
    def test_valida_varianza(self, var):
        with pytest.raises(ValueError, match="^sharpe_variance debe ser finita y >= 0$"):
            o.expected_max_sharpe(5, var)


class TestPsr:
    def test_formula_a_mano(self):
        got = o.probabilistic_sharpe(0.1, 0.0, 101, 0.0, 3.0)
        assert got == pytest.approx(NormalDist().cdf(0.1 * 10 / math.sqrt(1.005)))

    def test_usa_asimetria_y_curtosis_no_exceso(self):
        base = o.probabilistic_sharpe(0.2, 0.05, 250, 0.0, 3.0)
        skewed = o.probabilistic_sharpe(0.2, 0.05, 250, -1.0, 3.0)
        fat = o.probabilistic_sharpe(0.2, 0.05, 250, 0.0, 9.0)
        assert skewed < base and fat < base
        rad = 1 - (-1.0) * 0.2 + 0.5 * 0.04
        assert skewed == pytest.approx(NormalDist().cdf(0.15 * math.sqrt(249) / math.sqrt(rad)))

    def test_sr_igual_a_sr0_es_medio(self):
        assert o.probabilistic_sharpe(0.1, 0.1, 100, 0.0, 3.0) == pytest.approx(0.5)

    def test_no_definida(self):
        assert o.probabilistic_sharpe(0.1, 0.0, 1, 0.0, 3.0) is None
        assert o.probabilistic_sharpe(1.0, 0.0, 100, 3.0, 3.0) is None   # radicando negativo
        assert o.probabilistic_sharpe(1.0, 0.0, 100, 1.5, 3.0) is None   # radicando exactamente 0
        assert o.probabilistic_sharpe(0.1, 0.0, 100, 1.0, 3.0) == pytest.approx(
            NormalDist().cdf(0.1 * math.sqrt(99) / math.sqrt(0.905)))   # radicando en (0, 1]
        assert o.probabilistic_sharpe(0.1, 0.0, 100, float("nan"), 3.0) is None
        assert o.probabilistic_sharpe(0.1, 0.0, 2, 0.0, 3.0) is not None


class TestMomentsAndVerdict:
    def test_momentos(self):
        assert o._moments([-1.0, 1.0] * 10) == pytest.approx((0.0, 1.0))
        skew, kurt = o._moments([0.0] * 9 + [10.0])
        assert skew == pytest.approx(2.6666667, abs=1e-6) and kurt == pytest.approx(8.1111111, abs=1e-6)

    @pytest.mark.parametrize("dsr,expected", [
        (None, "no_calculable"), (0.95, "sin_senal_de_overfitting_detectada"), (0.99, "sin_senal_de_overfitting_detectada"),
        (0.949999, "dudoso"), (0.5, "dudoso"), (0.499999, "probablemente_ajustado_al_pasado"),
        (0.0, "probablemente_ajustado_al_pasado")])
    def test_veredicto(self, dsr, expected):
        assert o.verdict(dsr) == expected


class TestDeflatedSharpe:
    def setup_method(self):
        self.r = noise(1, 750, mu=0.0006)
        self.trials = [per_period_sharpe(noise(100 + s, 750)) for s in range(20)]

    def test_coincide_con_el_calculo_independiente(self):
        out = o.deflated_sharpe(self.r, self.trials, 20)
        mean = sum(self.trials) / 20
        var = sum((s - mean) ** 2 for s in self.trials) / 19
        sr0 = o.expected_max_sharpe(20, var)
        skew, kurt = o._moments(self.r)
        sr = per_period_sharpe(self.r)
        expected = NormalDist().cdf((sr - sr0) * math.sqrt(749) / math.sqrt(1 - skew * sr + (kurt - 1) / 4 * sr * sr))
        assert out["dsr"] == pytest.approx(expected) and out["psr"] == out["dsr"]
        assert out["sr_periodo"] == pytest.approx(sr) and out["sr0_periodo"] == pytest.approx(sr0)
        assert out["varianza_sharpes"] == pytest.approx(var)
        assert (out["n_trials"], out["n_obs"], out["estado"]) == (20, 750, "ok")
        assert out["asimetria"] == pytest.approx(skew) and out["curtosis"] == pytest.approx(kurt)
        assert out["metodo"] == "dsr_bailey_lopez_de_prado_v1"
        assert out["veredicto"] == o.verdict(out["dsr"])
        assert out["inferencia"]["trials"] == 20 and out["inferencia"]["validation_claim"] is False

    def test_mas_pruebas_bajan_el_dsr(self):
        few = o.deflated_sharpe(self.r, self.trials, 20)["dsr"]
        many = o.deflated_sharpe(self.r, self.trials, 2000)["dsr"]
        assert many < few

    def test_n_trials_por_defecto_es_el_numero_de_sharpes(self):
        assert o.deflated_sharpe(self.r, self.trials)["n_trials"] == 20

    def test_estrategia_de_ruido_elegida_entre_muchas_no_pasa(self):
        sharpes = [per_period_sharpe(noise(500 + s, 750)) for s in range(100)]
        best = max(range(100), key=lambda s: sharpes[s])
        series = noise(500 + best, 750)
        out = o.deflated_sharpe(series, sharpes, 100)
        naive = o.probabilistic_sharpe(per_period_sharpe(series), 0.0, 750, *o._moments(series))
        assert out["dsr"] < naive and out["dsr"] < o.DSR_OK
        assert out["veredicto"] in ("dudoso", "probablemente_ajustado_al_pasado")

    def test_muestra_insuficiente(self):
        short = noise(2, o.MIN_OBSERVATIONS - 1)
        out = o.deflated_sharpe(short, self.trials)
        assert out["estado"] == "muestra_insuficiente" and out["dsr"] is None and out["veredicto"] == "no_calculable"
        assert out["sr0_periodo"] is None
        assert o.deflated_sharpe([0.0] * 100, self.trials)["estado"] == "muestra_insuficiente"

    def test_exactamente_min_observaciones_ya_se_calcula(self):
        out = o.deflated_sharpe(noise(3, o.MIN_OBSERVATIONS), self.trials)
        assert out["estado"] == "ok" and out["dsr"] is not None

    def test_pruebas_insuficientes(self):
        out = o.deflated_sharpe(self.r, [0.05])
        assert out["estado"] == "pruebas_insuficientes" and out["dsr"] is None
        assert out["avisos"][-1] == "Hacen falta al menos 2 Sharpe de pruebas para estimar su varianza."
        assert o.deflated_sharpe(self.r, [], 5)["estado"] == "pruebas_insuficientes"
        with pytest.raises(ValueError):
            o.deflated_sharpe(self.r, [])

    def test_dos_sharpes_bastan(self):
        assert o.deflated_sharpe(self.r, [0.01, 0.03])["estado"] == "ok"

    def test_formula_no_definida(self, monkeypatch):
        monkeypatch.setattr(o, "probabilistic_sharpe", lambda *a: None)
        out = o.deflated_sharpe(self.r, self.trials)
        assert out["estado"] == "formula_no_definida" and out["dsr"] is None and out["veredicto"] == "no_calculable"
        assert out["sr0_periodo"] is not None

    @pytest.mark.parametrize("bad", [float("nan"), float("inf")])
    def test_sharpes_no_finitos(self, bad):
        with pytest.raises(ValueError, match="^Los Sharpe de las pruebas deben ser finitos$"):
            o.deflated_sharpe(self.r, [0.1, bad])

    @pytest.mark.parametrize("n", [0, 19, 1.5, True, -3])
    def test_n_trials_invalido(self, n):
        with pytest.raises(ValueError, match="^n_trials debe ser un entero >= al numero de Sharpe de pruebas aportados$"):
            o.deflated_sharpe(self.r, self.trials, n)

    def test_n_trials_igual_al_numero_de_sharpes_vale(self):
        assert o.deflated_sharpe(self.r, self.trials, 20)["n_trials"] == 20

    def test_avisos_fijos(self):
        assert o.deflated_sharpe(self.r, self.trials)["avisos"] == [
            "Umbrales del veredicto sin calibrar con datos.",
            "Supone pruebas independientes: con variantes correlacionadas el aviso es conservador.",
            "No prueba que la estrategia vaya a funcionar."]

    def test_n_trials_bool_se_rechaza_aunque_valga_1(self):
        with pytest.raises(ValueError):
            o.deflated_sharpe(self.r, [0.05], True)

    def test_claves_en_estado_no_calculable_y_inferencia_diaria(self):
        out = o.deflated_sharpe(noise(2, 5), self.trials)
        for k in ("sr0_periodo", "varianza_sharpes", "asimetria", "curtosis", "psr", "dsr"):
            assert k in out and out[k] is None
        assert set(out) == {"metodo", "n_trials", "n_obs", "sr_periodo", "sr0_periodo", "varianza_sharpes",
                            "asimetria", "curtosis", "psr", "dsr", "veredicto", "estado", "inferencia", "avisos"}
        ref = o.sharpe_inference(self.r, frequency="daily", periods_per_year=252, risk_free_per_period=0.0, trials=20)
        assert o.deflated_sharpe(self.r, self.trials, 20)["inferencia"] == ref
