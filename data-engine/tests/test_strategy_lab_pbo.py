"""PBO (CSCV) y simulaciones de ruido: referencia independiente, extremos y estados. Series sinteticas."""

from __future__ import annotations

import math
import random
from itertools import combinations
from statistics import mean, median, pstdev

import pytest

from app.services import strategy_lab_pbo as p


def gauss_series(seed, n, mu=0.0, sd=0.01):
    rng = random.Random(seed)
    return [rng.gauss(mu, sd) for _ in range(n)]


def trials(n_strats=6, n=200, seed=0, mus=None):
    return {f"s{i}": gauss_series(seed * 100 + i, n, (mus or {}).get(i, 0.0)) for i in range(n_strats)}


def sharpe(xs):
    return mean(xs) / pstdev(xs)


def reference_pbo(data, n_blocks, combos=None):
    size = len(next(iter(data.values()))) // n_blocks
    off = len(next(iter(data.values()))) - size * n_blocks
    logits, lost, is_best, oos_best = [], 0, [], []
    for combo in combos or combinations(range(n_blocks), n_blocks // 2):
        def pick(series, wanted):
            return [x for b in wanted for x in series[off + b * size: off + (b + 1) * size]]
        rest = [b for b in range(n_blocks) if b not in combo]
        ins = {k: sharpe(pick(v, combo)) for k, v in data.items()}
        outs = {k: sharpe(pick(v, rest)) for k, v in data.items()}
        best = max(ins, key=lambda k: ins[k])
        below = sum(1 for k in outs if outs[k] < outs[best])
        ties = sum(1 for k in outs if outs[k] == outs[best]) - 1
        omega = (below + 1 + ties / 2) / (len(data) + 1)
        logits.append(math.log(omega / (1 - omega)))
        lost += outs[best] < 0
        is_best.append(ins[best])
        oos_best.append(outs[best])
    return (sum(1 for x in logits if x <= 0) / len(logits), median(logits), lost / len(logits), len(logits),
            mean(is_best), mean(oos_best))


class TestPbo:
    def test_coincide_con_la_referencia_independiente(self):
        data = trials(6, 200, 1)
        out = p.pbo_cscv(data, n_blocks=8)
        pbo, med, lost, count, is_mean, oos_mean = reference_pbo(data, 8)
        assert out["sharpe_is_medio"] == pytest.approx(is_mean)
        assert out["sharpe_oos_medio"] == pytest.approx(oos_mean)
        assert out["pbo"] == pytest.approx(pbo) and out["logit_mediana"] == pytest.approx(med)
        assert out["prob_perdida_oos"] == pytest.approx(lost)
        assert (out["n_combinaciones"], out["n_estrategias"], out["n_bloques"]) == (70, 6, 8)
        assert out["sesiones_por_bloque"] == 25 and out["muestreado"] is False and out["estado"] == "ok"
        assert out["veredicto"] == p.pbo_verdict(out["pbo"]) and out["descartadas"] == []

    def test_resto_se_descarta_por_lo_antiguo(self):
        data = trials(5, 207, 2)
        out = p.pbo_cscv(data, n_blocks=8)
        cut = {k: v[7:] for k, v in data.items()}
        assert out == p.pbo_cscv(cut, n_blocks=8)
        pbo = reference_pbo(data, 8)[0]
        assert out["pbo"] == pytest.approx(pbo)

    def test_habilidad_persistente_da_pbo_cero(self):
        data = {"mala": gauss_series(1, 400, -0.002), "neutra": gauss_series(2, 400, 0.0),
                "buena": gauss_series(3, 400, 0.004)}
        out = p.pbo_cscv(data, n_blocks=8)
        assert out["pbo"] == 0.0 and out["veredicto"] == "sin_senal_de_sobreajuste"
        assert out["sharpe_oos_medio"] > 0 and out["prob_perdida_oos"] == 0.0

    def test_ruido_da_pbo_cercano_a_la_mitad_en_promedio(self):
        values = [p.pbo_cscv(trials(10, 320, s), n_blocks=8)["pbo"] for s in range(20)]
        assert 0.3 < mean(values) < 0.7

    def test_mejor_en_muestra_empeora_fuera(self):
        out = p.pbo_cscv(trials(30, 320, 7), n_blocks=8)
        assert out["sharpe_is_medio"] > out["sharpe_oos_medio"]

    def test_muestreo_determinista_y_declarado(self):
        data = trials(5, 320, 3)
        a = p.pbo_cscv(data, n_blocks=16, max_combinations=100, seed=5)
        assert a["muestreado"] is True and a["n_combinaciones"] == 100
        assert a == p.pbo_cscv(data, n_blocks=16, max_combinations=100, seed=5)
        other = p.pbo_cscv(data, n_blocks=16, max_combinations=100, seed=6)
        assert other["muestreado"] is True and other["n_combinaciones"] == 100
        full = p.pbo_cscv(data, n_blocks=8, max_combinations=70)
        assert full["muestreado"] is False and full["n_combinaciones"] == 70
        assert p.pbo_cscv(data, n_blocks=8, max_combinations=69)["muestreado"] is True

    def test_muestreo_usa_las_combinaciones_de_la_semilla(self):
        data = trials(5, 320, 3)
        results = []
        for seed in (5, 6):
            combos = random.Random(seed).sample(list(combinations(range(16), 8)), 100)
            out = p.pbo_cscv(data, n_blocks=16, max_combinations=100, seed=seed)
            pbo, med, lost, count, is_mean, oos_mean = reference_pbo(data, 16, combos)
            assert (out["pbo"], out["n_combinaciones"]) == (pytest.approx(pbo), count)
            assert out["logit_mediana"] == pytest.approx(med) and out["sharpe_oos_medio"] == pytest.approx(oos_mean)
            results.append((out["pbo"], out["logit_mediana"]))
        assert results[0] != results[1]

    def test_serie_constante_se_descarta_con_motivo(self):
        data = trials(4, 200, 4)
        data["plana"] = [0.001] * 200
        out = p.pbo_cscv(data, n_blocks=8)
        assert out["n_estrategias"] == 4
        assert out["descartadas"] == [{"estrategia": "plana", "motivo": "serie constante (sin varianza)"}]

    def test_bordes_de_parametros_validos(self):
        assert p._sharpe_from(2, 0.0, 2e-18) is None
        assert p._sharpe_from(2, 0.0, 3e-18) == 0.0
        small = trials(3, 80, 9)
        assert p.pbo_cscv(small, n_blocks=4)["estado"] == "ok"
        assert p.pbo_cscv(trials(3, 120, 9), n_blocks=6)["estado"] == "ok"
        assert p.pbo_cscv(trials(3, 400, 9), n_blocks=20, max_combinations=50)["n_combinaciones"] == 50
        assert p.pbo_cscv(small, n_blocks=4, max_combinations=1)["n_combinaciones"] == 1
        data = trials(5, 320, 3)
        assert p.pbo_cscv(data, n_blocks=16, max_combinations=100) == p.pbo_cscv(
            data, n_blocks=16, max_combinations=100, seed=0)
        assert p.pbo_cscv(data, n_blocks=8)["metodo"] == "pbo_cscv_bailey_v1"

    def test_constante_primera_no_corta_el_resto(self):
        data = {"plana": [0.001] * 200, **trials(4, 200, 4)}
        out = p.pbo_cscv(data, n_blocks=8)
        assert out["n_estrategias"] == 4 and len(out["descartadas"]) == 1 and out["estado"] == "ok"

    def test_empate_en_muestra_elige_la_primera_de_la_lista(self):
        a = gauss_series(1, 200)
        b = a[:175] + gauss_series(2, 25)  # distinta solo en el ultimo bloque
        data = {"a": a, "b": b, "c": gauss_series(3, 200)}
        out = p.pbo_cscv(data, n_blocks=8)
        pbo, med, lost, *_ = reference_pbo(data, 8)
        assert out["pbo"] == pytest.approx(pbo) and out["prob_perdida_oos"] == pytest.approx(lost)
        assert out["logit_mediana"] == pytest.approx(med)

    def test_claves_en_estados_sin_calculo(self):
        keys = {"metodo", "estado", "pbo", "veredicto", "n_estrategias", "n_bloques", "sesiones_por_bloque",
                "n_combinaciones", "muestreado", "logit_mediana", "prob_perdida_oos", "sharpe_is_medio",
                "sharpe_oos_medio", "descartadas", "avisos"}
        for out in (p.pbo_cscv(trials(3, 40, 1), n_blocks=8), p.pbo_cscv(trials(1, 200, 1), n_blocks=8)):
            assert set(out) == keys and out["pbo"] is None
            assert all(out[k] is None for k in ("logit_mediana", "prob_perdida_oos", "sharpe_is_medio",
                                                "sharpe_oos_medio"))
            assert out["n_combinaciones"] == 0 and out["muestreado"] is False

    def test_estados(self):
        short = p.pbo_cscv(trials(4, 8 * 19, 5), n_blocks=8)
        assert short["estado"] == "muestra_insuficiente" and short["pbo"] is None
        assert short["veredicto"] == "no_calculable"
        assert p.pbo_cscv(trials(4, 8 * 20, 5), n_blocks=8)["estado"] == "ok"
        one = p.pbo_cscv(trials(1, 200, 5), n_blocks=8)
        assert one["estado"] == "pruebas_insuficientes" and one["pbo"] is None
        assert one["avisos"][-1] == "Hacen falta al menos 2 estrategias con varianza para calcular el PBO."
        none = p.pbo_cscv({}, n_blocks=8)
        assert none["estado"] == "muestra_insuficiente" and none["n_estrategias"] == 0
        flat = {"a": [0.001] * 200, "b": gauss_series(1, 200)}
        assert p.pbo_cscv(flat, n_blocks=8)["estado"] == "pruebas_insuficientes"

    def test_bloque_constante_no_entra_en_la_combinacion(self):
        a = [0.0] * 25 + gauss_series(1, 175)
        out = p.pbo_cscv({"a": a, "b": gauss_series(2, 200), "c": gauss_series(3, 200)}, n_blocks=8)
        assert out["estado"] == "ok" and out["n_combinaciones"] == 70

    def test_combinaciones_sin_dos_estrategias_validas_se_saltan(self):
        def only_in(seed, blocks):
            x = gauss_series(seed, 200)
            return [v if (i // 25) in blocks else 0.0 for i, v in enumerate(x)]
        none = p.pbo_cscv({"a": only_in(1, {0}), "b": only_in(2, {0}), "c": gauss_series(3, 200)}, n_blocks=8)
        assert none["estado"] == "pruebas_insuficientes" and none["pbo"] is None and none["n_combinaciones"] == 0
        part = p.pbo_cscv({"a": only_in(1, {0, 1}), "b": only_in(2, {0, 1}), "c": gauss_series(3, 200)}, n_blocks=8)
        assert part["estado"] == "ok" and 0 < part["n_combinaciones"] < 70

    def test_empate_cuenta_medio_puesto(self):
        same = gauss_series(1, 200)
        out = p.pbo_cscv({"a": same, "b": list(same)}, n_blocks=8)
        assert out["pbo"] == 1.0 and out["logit_mediana"] == pytest.approx(0.0)

    def test_validaciones(self):
        data = trials(3, 200, 6)
        for bad in (2, 5, 22, True, 8.0):
            with pytest.raises(ValueError, match="^n_blocks debe ser par y estar entre 4 y 20$"):
                p.pbo_cscv(data, n_blocks=bad)
        for bad in (0, True, 1.5):
            with pytest.raises(ValueError, match="^max_combinations debe ser un entero >= 1$"):
                p.pbo_cscv(data, max_combinations=bad)
        with pytest.raises(ValueError, match="^Todas las series deben tener la misma longitud$"):
            p.pbo_cscv({"a": [0.1] * 100, "b": [0.1] * 99})
        with pytest.raises(ValueError, match="^Los retornos deben ser finitos$"):
            p.pbo_cscv({"a": [0.1] * 99 + [float("nan")], "b": [0.1] * 100})

    @pytest.mark.parametrize("pbo,expected", [
        (None, "no_calculable"), (0.5, "sobreajuste_probable"), (0.49, "dudoso"), (0.25, "dudoso"),
        (0.24, "sin_senal_de_sobreajuste"), (0.0, "sin_senal_de_sobreajuste")])
    def test_veredicto(self, pbo, expected):
        assert p.pbo_verdict(pbo) == expected


class TestNoise:
    def test_reproducible_y_ordenado(self):
        a = p.noise_best_of_n(300, 5, 1.0, n_sim=100, seed=3)
        assert a == p.noise_best_of_n(300, 5, 1.0, n_sim=100, seed=3)
        assert a["mediana_mejor"] <= a["p95_mejor"]
        assert (a["n_obs"], a["n_trials"], a["n_sim"], a["seed"]) == (300, 5, 100, 3)
        assert a["periodos_por_ano"] == 252 and a["sharpe_observado"] == 1.0

    def test_mas_pruebas_mas_sharpe_por_azar(self):
        one = p.noise_best_of_n(250, 1, 0.0, n_sim=200)
        many = p.noise_best_of_n(250, 30, 0.0, n_sim=200)
        assert many["mediana_mejor"] > one["mediana_mejor"] + 0.4
        assert abs(one["mediana_mejor"]) < 0.25
        sd = math.sqrt(252 / 250)  # Sharpe anual de ruido: ~N(0, sqrt(252/T))
        assert one["p95_mejor"] == pytest.approx(1.645 * sd, abs=0.35)

    def test_semilla_por_defecto_y_tope_exacto(self, monkeypatch):
        assert p.noise_best_of_n(50, 2, 1.0, n_sim=20) == p.noise_best_of_n(50, 2, 1.0, n_sim=20, seed=0)
        assert p.noise_best_of_n(50, 2, 1.0, n_sim=20)["seed"] == 0
        monkeypatch.setattr(p, "MAX_NOISE_WORK", 1000)
        p.noise_best_of_n(100, 10, 1.0, n_sim=1)
        with pytest.raises(ValueError, match="^Simulacion demasiado grande"):
            p.noise_best_of_n(100, 10, 1.0, n_sim=2)
        data = gauss_series(1, 100)
        assert p.bootstrap_sharpe_pvalue(data, n_sim=10)["estado"] == "ok"
        assert p.bootstrap_sharpe_pvalue(data, n_sim=10)["seed"] == 0
        with pytest.raises(ValueError, match="^Simulacion demasiado grande"):
            p.bootstrap_sharpe_pvalue(data, n_sim=11)

    def test_replica_independiente_de_la_simulacion(self):
        rng = random.Random(4)
        maxima = sorted(max(p.annual_sharpe([rng.gauss(0.0, 1.0) for _ in range(60)]) for _ in range(3))
                        for _ in range(100))
        out = p.noise_best_of_n(60, 3, 0.7, n_sim=100, seed=4)
        assert out["mediana_mejor"] == maxima[50] and out["p95_mejor"] == maxima[94]
        assert out["p_valor"] == pytest.approx((sum(1 for m in maxima if m >= 0.7) + 1) / 101)
        assert out == {"metodo": "ruido_mejor_de_n_v1", "n_obs": 60, "n_trials": 3, "n_sim": 100, "seed": 4,
                       "sharpe_observado": 0.7, "mediana_mejor": maxima[50], "p95_mejor": maxima[94],
                       "p_valor": out["p_valor"], "periodos_por_ano": 252,
                       "avisos": ["El azar solo: series gaussianas independientes sin ventaja; colas gruesas "
                                  "no modeladas."]}

    @pytest.mark.parametrize("n_sim,index", [(37, 35), (7, 6), (21, 19), (40, 37)])
    def test_p95_con_n_sim_no_multiplo_de_20(self, n_sim, index):
        rng = random.Random(2)
        maxima = sorted(max(p.annual_sharpe([rng.gauss(0.0, 1.0) for _ in range(40)]) for _ in range(2))
                        for _ in range(n_sim))
        out = p.noise_best_of_n(40, 2, 0.5, n_sim=n_sim, seed=2)
        assert out["p95_mejor"] == maxima[index] and out["mediana_mejor"] == maxima[n_sim // 2]

    def test_valores_por_defecto(self):
        import inspect
        noise = inspect.signature(p.noise_best_of_n).parameters
        boot = inspect.signature(p.bootstrap_sharpe_pvalue).parameters
        assert (noise["n_sim"].default, noise["seed"].default) == (500, 0)
        assert (boot["n_sim"].default, boot["block"].default, boot["seed"].default) == (500, 10, 0)

    def test_empate_exacto_con_un_maximo_simulado_cuenta(self):
        base = p.noise_best_of_n(100, 3, 1.0, n_sim=50)
        tie = p.noise_best_of_n(100, 3, base["mediana_mejor"], n_sim=50)
        assert tie["p_valor"] == pytest.approx(26 / 51)

    def test_p_valor_extremos(self):
        n = 100
        high = p.noise_best_of_n(100, 3, 50.0, n_sim=n)
        assert high["p_valor"] == pytest.approx(1 / (n + 1))
        low = p.noise_best_of_n(100, 3, -50.0, n_sim=n)
        assert low["p_valor"] == pytest.approx(1.0)

    def test_validaciones(self):
        for kwargs in ({"n_obs": 0}, {"n_trials": 0}, {"n_sim": 0}, {"n_obs": True}, {"n_trials": 1.5}):
            base = {"n_obs": 100, "n_trials": 2, "observed_sharpe": 1.0, "n_sim": 10}
            base.update(kwargs)
            with pytest.raises(ValueError, match=r"^(n_obs|n_trials|n_sim) debe ser un entero >= 1$"):
                p.noise_best_of_n(**base)
        with pytest.raises(ValueError, match="^n_obs debe ser >= 20$"):
            p.noise_best_of_n(19, 2, 1.0, n_sim=10)
        p.noise_best_of_n(20, 2, 1.0, n_sim=10)
        with pytest.raises(ValueError, match="^observed_sharpe debe ser finito$"):
            p.noise_best_of_n(100, 2, float("nan"), n_sim=10)
        with pytest.raises(ValueError, match="^Simulacion demasiado grande"):
            p.noise_best_of_n(1000, 100, 1.0, n_sim=51)


class TestBootstrap:
    def test_ventaja_real_da_p_pequeno_y_ruido_no(self):
        good = p.bootstrap_sharpe_pvalue(gauss_series(1, 500, 0.002), n_sim=300)
        assert good["p_valor"] < 0.05 and good["estado"] == "ok"
        ps = [p.bootstrap_sharpe_pvalue(gauss_series(s, 500, 0.0), n_sim=200)["p_valor"] for s in range(10)]
        assert 0.15 < mean(ps) < 0.85

    def test_reproducible_y_p_minimo(self):
        data = gauss_series(2, 300, 0.01)
        a = p.bootstrap_sharpe_pvalue(data, n_sim=50, seed=4)
        assert a == p.bootstrap_sharpe_pvalue(data, n_sim=50, seed=4)
        assert a["p_valor"] == pytest.approx(1 / 51)
        assert a["sharpe_observado"] == pytest.approx(p.annual_sharpe(data))

    def test_campos_declarados_y_n_sim_uno(self):
        data = gauss_series(9, 100)
        out = p.bootstrap_sharpe_pvalue(data, n_sim=1, block=7, seed=2)
        assert out["metodo"] == "bootstrap_por_bloques_v1" and out["n_obs"] == 100 and out["n_sim"] == 1
        assert (out["block"], out["seed"]) == (7, 2) and out["p_valor"] in (0.5, 1.0)
        assert out["avisos"] == ["Hipotesis nula: serie sin media; los bloques conservan la dependencia corta."]

    def test_valor_exacto_con_replica_independiente(self):
        data = gauss_series(13, 100, 0.0)
        n, block, n_sim, seed = 100, 7, 60, 3
        mean_ = sum(data) / n
        centred = [x - mean_ for x in data]
        rng = random.Random(seed)
        observed = p.annual_sharpe(data)
        hits = 0
        for _ in range(n_sim):
            sample = []
            while len(sample) < n:
                start = rng.randrange(n)
                sample.extend(centred[(start + k) % n] for k in range(block))
            hits += p.annual_sharpe(sample[:n]) >= observed
        out = p.bootstrap_sharpe_pvalue(data, n_sim=n_sim, block=block, seed=seed)
        assert out["p_valor"] == (hits + 1) / (n_sim + 1)
        assert out["sharpe_observado"] == observed and 0 < hits < n_sim

    def test_semilla_distinta_cambia_y_misma_repite(self):
        data = gauss_series(12, 200, 0.0)
        a = p.bootstrap_sharpe_pvalue(data, n_sim=300, seed=1)
        assert a == p.bootstrap_sharpe_pvalue(data, n_sim=300, seed=1)
        assert 0.02 < a["p_valor"] < 0.98
        assert a["p_valor"] != p.bootstrap_sharpe_pvalue(data, n_sim=300, seed=2)["p_valor"]

    def test_serie_negativa_p_cercano_a_uno(self):
        assert p.bootstrap_sharpe_pvalue(gauss_series(3, 300, -0.01), n_sim=50)["p_valor"] == pytest.approx(1.0)

    def test_muestra_insuficiente(self):
        for data in ([0.01] * 10, [0.01] * 100, gauss_series(1, 30)):
            out = p.bootstrap_sharpe_pvalue(data, n_sim=10, block=40 if len(data) == 30 else 10)
            assert out["estado"] == "muestra_insuficiente" and out["p_valor"] is None
        ok = p.bootstrap_sharpe_pvalue(gauss_series(1, 30), n_sim=10, block=30)
        assert ok["estado"] == "ok"

    def test_bloques_largos_y_cortos_cambian_el_resultado(self):
        data = [0.01 * math.sin(i / 5) + x for i, x in enumerate(gauss_series(5, 400, 0.0, 0.002))]
        a = p.bootstrap_sharpe_pvalue(data, n_sim=100, block=1)
        b = p.bootstrap_sharpe_pvalue(data, n_sim=100, block=40)
        assert a["block"] == 1 and b["block"] == 40 and a["p_valor"] != b["p_valor"]

    def test_validaciones(self):
        for kw in ({"n_sim": 0}, {"block": 0}, {"n_sim": True}, {"block": 1.5}):
            with pytest.raises(ValueError, match="^n_sim y block deben ser enteros >= 1$"):
                p.bootstrap_sharpe_pvalue(gauss_series(1, 100), **kw)
        with pytest.raises(ValueError, match="^Los retornos deben ser finitos$"):
            p.bootstrap_sharpe_pvalue([0.1, float("inf")] * 50)
        with pytest.raises(ValueError, match="^Simulacion demasiado grande"):
            p.bootstrap_sharpe_pvalue(gauss_series(1, 1000), n_sim=5001)


def _series_lcg(seed_r: int, n: int = 1495) -> list[float]:
    out = []
    x = seed_r
    for i in range(n):
        x = (1103515245 * x + 12345) % (2**31)
        out.append((x / 2**31 - 0.5) * 0.02)
    return out


def _fixture_cinco():
    return {f"c{k}": [r + 0.0003 * (k - 2) for r in _series_lcg(k * 977 + 13)] for k in range(5)}


class TestSeedFijada:
    def test_seed_reproducible(self):
        cand = _fixture_cinco()
        assert p.pbo_cscv(cand, seed=5)["pbo"] == p.pbo_cscv(cand, seed=5)["pbo"]

    def test_seed_cambia_el_resultado_valores_clavados(self):
        cand = _fixture_cinco()
        assert p.pbo_cscv(cand, seed=0)["pbo"] == pytest.approx(0.0026666666666666666)
        assert p.pbo_cscv(cand, seed=5)["pbo"] == pytest.approx(0.002)
