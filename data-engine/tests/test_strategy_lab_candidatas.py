"""Candidatas del lote: ERC exacto, filtro a caja, timing mensual, coste de turnover exacto,
escalado de vol con tope y prestamo, y benchmark SPY vol10. Series sinteticas de precision exacta.
"""
from __future__ import annotations

import datetime as dt
import math

import pytest

from app.services import strategy_lab_candidatas as c
from app.services.strategy_lab_lote import run_lote


def fechas_desde(inicio: dt.date, n: int) -> list[dt.date]:
    return [inicio + dt.timedelta(days=i) for i in range(n)]


def panel_constante(simbolos, n, precio=100.0):
    return {s: [precio] * n for s in simbolos}


def pat(simbolo, n, up, down):
    """Serie que alterna dos retornos exactos."""
    p = [100.0]
    for i in range(n - 1):
        p.append(p[-1] * (1 + (up if i % 2 == 0 else down)))
    return p


class TestFinesDeMes:
    def test_detecta_ultimo_dia_de_cada_mes(self):
        fechas = fechas_desde(dt.date(2020, 1, 1), 60)  # enero + febrero 2020 (bisiesto)
        fines = c._fines_de_mes(fechas, 60)
        assert fines == [30, 59]
        assert fechas[30] == dt.date(2020, 1, 31)
        assert fechas[59] == dt.date(2020, 2, 29)

    def test_ultimo_indice_siempre_cuenta(self):
        fechas = fechas_desde(dt.date(2021, 3, 10), 10)
        assert c._fines_de_mes(fechas, 10) == [9]

    def test_recorte_en_b(self):
        fechas = fechas_desde(dt.date(2020, 1, 1), 60)
        assert c._fines_de_mes(fechas, 15) == [14]


class TestRetornosYCov:
    def test_retornos_exactos(self):
        assert c._retornos([100.0, 110.0, 99.0], 1, 3) == pytest.approx([0.10, -0.10])

    def test_cov_poblacional_exacta(self):
        cov = c._cov_diaria([[0.01, -0.01, 0.0], [0.02, -0.02, 0.0]])  # medias 0
        assert cov[0][0] == pytest.approx((0.01**2 + 0.01**2) / 3)
        assert cov[0][1] == pytest.approx(2 * cov[0][0])
        assert cov[1][1] == pytest.approx(4 * cov[0][0])

    def test_cov_con_media_no_nula(self):
        cov = c._cov_diaria([[0.01, -0.01, 0.02]])
        media = 0.02 / 3
        assert cov[0][0] == pytest.approx(
            ((0.01 - media) ** 2 + (-0.01 - media) ** 2 + (0.02 - media) ** 2) / 3)

    def test_cov_cruzada_con_medias_distintas_no_nulas(self):
        ra, rb = [0.01, -0.01, 0.02], [0.03, 0.01, -0.01]
        ma, mb = sum(ra) / 3, sum(rb) / 3
        cov = c._cov_diaria([ra, rb])
        assert ma != 0 and mb != 0 and ma != mb
        esperado = sum((ra[k] - ma) * (rb[k] - mb) for k in range(3)) / 3
        assert cov[0][1] == pytest.approx(esperado)
        assert cov[1][0] == pytest.approx(esperado)
        assert cov[1][1] == pytest.approx(sum((x - mb) ** 2 for x in rb) / 3)


class TestErc:
    def test_incorrelado_es_inversa_volatilidad_exacta(self):
        # ERC en activos incorrelados iguala w_i*sigma_i: pesos proporcionales a 1/sigma
        cov = [[1e-4, 0.0, 0.0], [0.0, 4e-4, 0.0], [0.0, 0.0, 9e-4]]
        w = c._erc(cov)
        esperado = [1.0, 0.5, 1.0 / 3.0]
        s = sum(esperado)
        assert w == pytest.approx([x / s for x in esperado], abs=1e-9)
        assert sum(w) == pytest.approx(1.0)

    def test_simetrico_da_pesos_iguales(self):
        cov = [[1e-4, 0.5e-4], [0.5e-4, 1e-4]]
        assert c._erc(cov) == pytest.approx([0.5, 0.5], abs=1e-12)

    def test_contribuciones_al_riesgo_iguales(self):
        cov = [[4e-4, 1e-4, 0.0], [1e-4, 1e-4, 0.5e-4], [0.0, 0.5e-4, 9e-4]]
        w = c._erc(cov)
        sw = [sum(cov[i][j] * w[j] for j in range(3)) for i in range(3)]
        rc = [w[i] * sw[i] for i in range(3)]
        assert rc[0] == pytest.approx(rc[1], rel=1e-9)
        assert rc[1] == pytest.approx(rc[2], rel=1e-9)

    def test_sin_converger_en_los_sweeps_dados_devuelve_normalizado(self):
        cov = [[4e-4, 1e-4], [1e-4, 1e-4]]
        w = c._erc(cov, sweeps=1, tol=0.0)  # nunca converge: agota el bucle
        assert sum(w) == pytest.approx(1.0)
        assert all(x > 0 for x in w)

    def test_varianza_grande_no_cae_en_reparto_de_emergencia(self):
        # volatilidades diarias enormes (100 y 200): total < 1 pero ERC valido (incorrelado -> 1/sigma)
        assert c._erc([[1e4, 0.0], [0.0, 4e4]]) == pytest.approx([2 / 3, 1 / 3], abs=1e-9)

    def test_covarianza_exactamente_nula_reparto_uniforme(self):
        assert c._erc([[0.0, 0.0], [0.0, 0.0]]) == [0.5, 0.5]

    def test_converge_antes_del_tope(self):
        cov = [[1e-4, 0.9e-4], [0.9e-4, 1e-4]]
        assert c._erc(cov, sweeps=200) == pytest.approx([0.5, 0.5], abs=1e-9)


class TestTbill:
    def test_sin_tipos_da_cero(self):
        assert c._tbill_dia(None, 3) == 0.0
        assert c._tbill_dia({}, 3) == 0.0

    def test_tasa_anual_a_diaria(self):
        assert c._tbill_dia({"TBILL": [0.0, 0.0252]}, 1) == pytest.approx(0.0001)


class TestPesosErcFiltro:
    def _panel_tendencia(self, n):
        """S0 sube siempre, S1 baja siempre, S2 sube; el filtro debe sacar a S1."""
        return {"S0": pat("S0", n, 0.001, 0.0005), "S1": pat("S1", n, -0.001, -0.0005),
                "S2": pat("S2", n, 0.002, 0.001)}

    def test_filtro_manda_a_caja_al_que_no_bate_tbill(self):
        n = 400
        precios = self._panel_tendencia(n)
        tipos = {"TBILL": [0.10] * n}  # 10 % anual: las subidas de S0/S2 lo baten, S1 no
        w = c._pesos_erc_filtro(precios, tipos, ("S0", "S1", "S2"), 399, None, 1.0)
        assert w[1] == 0.0
        assert w[0] > 0 and w[2] > 0
        assert sum(w) < 1.0  # la porcion de S1 queda en caja, no se reparte

    def test_tbill_alto_deja_todo_en_caja(self):
        n = 400
        precios = self._panel_tendencia(n)
        tipos = {"TBILL": [0.50] * n}
        assert c._pesos_erc_filtro(precios, tipos, ("S0", "S1", "S2"), 399, None, 1.0) == [0.0, 0.0, 0.0]

    def test_sin_tipos_solo_importa_el_precio(self):
        n = 400
        w = c._pesos_erc_filtro(self._panel_tendencia(n), None, ("S0", "S1", "S2"), 399, None, 1.0)
        assert w[1] == 0.0
        assert w[0] > 0 and w[2] > 0
        assert sum(w) < 1.0  # la porcion de S1 queda en caja

    def test_escalado_vol_objetivo_exacto(self):
        # Retornos alternos 0.02/-0.01: media 0.005, sigma_d poblacional 0.015, deriva positiva
        n = 400
        precios = {"S0": pat("S0", n, 0.02, -0.01), "S1": pat("S1", n, 0.02, -0.01)}
        w = c._pesos_erc_filtro(precios, None, ("S0", "S1"), 399, 0.10, 2.0)
        sigma_cartera = 0.015 * math.sqrt(252)  # S0 y S1 identicos: correlacion 1
        k = min(2.0, 0.10 / sigma_cartera)
        assert k < 2.0  # sin tope en este caso
        assert w == pytest.approx([k / 2, k / 2], rel=1e-6)

    def test_tope_de_apalancamiento(self):
        n = 400
        precios = {"S0": pat("S0", n, 0.002, -0.001), "S1": pat("S1", n, 0.002, -0.001)}
        w = c._pesos_erc_filtro(precios, None, ("S0", "S1"), 399, 0.50, 2.0)
        assert sum(w) == pytest.approx(2.0, rel=1e-6)  # el tope manda

    def test_sigma_casi_cero_no_explota(self):
        n = 400
        precios = {"S0": [100.0 + 1e-9 * i for i in range(n)], "S1": [50.0 + 1e-9 * i for i in range(n)]}
        w = c._pesos_erc_filtro(precios, None, ("S0", "S1"), 399, 0.10, 2.0)
        assert all(x >= 0 for x in w)
        assert sum(w) == pytest.approx(1.0)  # sigma ~ 0: guarda k=1, sin apalancar ni explotar


def precios_desde_retornos(rets, p0=100.0):
    """rets[t] es el retorno del dia t (indice 0 sin usar); devuelve precios[0..len-1]."""
    p = [p0]
    for t in range(1, len(rets)):
        p.append(p[-1] * (1 + rets[t]))
    return p


class TestVentanasExactas:
    """Clava los bordes de las ventanas de 252/126 dias con picos en los dias frontera."""

    def test_ventana_cov_252_exacta(self):
        m, n = 399, 400
        r0 = [0.0] * (n + 1)
        r0[148] = 0.10   # el mas antiguo que entra (t = m-251)
        r0[399] = 0.20   # el mas reciente (t = m)
        r0[147] = 0.50   # justo fuera: no debe contar
        r1 = [0.0] * (n + 1)
        r1[300] = 0.15
        precios = {"S0": precios_desde_retornos(r0), "S1": precios_desde_retornos(r1)}
        w = c._pesos_erc_filtro(precios, None, ("S0", "S1"), m, None, 1.0)
        # covarianzas diagonales exactas (los picos no se solapan)
        v0 = [r0[t] for t in range(148, 400)]
        v1 = [r1[t] for t in range(148, 400)]
        m0, m1 = sum(v0) / 252, sum(v1) / 252
        s0 = math.sqrt(sum((x - m0) ** 2 for x in v0) / 252)
        s1 = math.sqrt(sum((x - m1) ** 2 for x in v1) / 252)
        esperado = [1 / s0, 1 / s1]
        z = sum(esperado)
        assert w == pytest.approx([x / z for x in esperado], rel=1e-9)

    def test_ventana_tbill_252_exacta(self):
        m, n = 399, 400
        r = [0.001] * (n + 1)  # subida suave: 12m ~ 28,7 %

        def w_con_pico(dia):
            tipos = {"TBILL": [0.0] * (n + 1)}
            tipos["TBILL"][dia] = 126.0  # r_tb = 0.5 si el dia cae en la ventana
            precios = {"S0": precios_desde_retornos(r)}
            return c._pesos_erc_filtro(precios, tipos, ("S0",), m, None, 1.0)

        assert w_con_pico(148) == [0.0]   # t = m-251 entra en la ventana
        assert w_con_pico(399) == [0.0]   # t = m entra
        assert w_con_pico(147)[0] > 0.0   # t = m-252 queda fuera
        assert w_con_pico(0)[0] > 0.0     # muy atras: fuera

    def test_filtro_igualdad_exacta_excluye(self):
        m, n = 399, 400
        precios = {"S0": precios_desde_retornos([0.0] * (n + 1)),      # retorno 12m = 0
                   "S1": precios_desde_retornos([0.001] * (n + 1))}
        w = c._pesos_erc_filtro(precios, None, ("S0", "S1"), m, None, 1.0)
        assert w[0] == 0.0  # 0 <= 0 (tbill sin tipos): empate con el T-bill excluye
        assert w[1] > 0.0

    def test_ventana_vol_126_exacta(self):
        m, n = 399, 400
        r = [0.001] * (n + 1)
        r[274] = 0.10  # t = m-125: el mas antiguo de la ventana de 126
        r[273] = 0.90  # justo fuera: no debe contar
        precios = {"S0": precios_desde_retornos(r)}
        w = c._pesos_erc_filtro(precios, None, ("S0",), m, 0.10, 2.0)
        v = [r[t] for t in range(274, 400)]
        media = sum(v) / 126
        sigma = math.sqrt(sum((x - media) ** 2 for x in v) / 126 * 252)
        k = min(2.0, 0.10 / sigma)
        assert w == pytest.approx([k], rel=1e-9)


class TestPesosSpyVol:
    def test_peso_exacto(self):
        n = 200
        precios = {"SPY": pat("SPY", n, 0.02, -0.02)}
        w = c._pesos_spy_vol(precios, None, 199, 0.10)
        sigma = 0.02 * math.sqrt(252)
        assert w == pytest.approx([min(1.0, 0.10 / sigma)], rel=1e-9)

    def test_tope_uno(self):
        n = 200
        precios = {"SPY": pat("SPY", n, 0.001, -0.001)}
        assert c._pesos_spy_vol(precios, None, 199, 0.10) == [1.0]

    def test_serie_plana_da_uno(self):
        n = 200
        assert c._pesos_spy_vol({"SPY": [100.0] * n}, None, 199, 0.10) == [1.0]

    def test_ventana_vol_126_exacta(self):
        m, n = 399, 400
        r = [0.001] * (n + 1)
        r[274] = 0.10  # t = m-125: el mas antiguo de la ventana
        r[273] = 0.90  # justo fuera: no debe contar
        w = c._pesos_spy_vol({"SPY": precios_desde_retornos(r)}, None, m, 0.10)
        v = [r[t] for t in range(274, 400)]
        media = sum(v) / 126
        sigma = math.sqrt(sum((x - media) ** 2 for x in v) / 126 * 252)
        assert w == pytest.approx([min(1.0, 0.10 / sigma)], rel=1e-9)


class TestMotorMensual:
    """Convencion de indices: con a=1, out[t-1] es el retorno del dia t. Cierres de mes de 2020:
    enero -> m=30 (ejecuta t=31), febrero -> m=59 (ejecuta t=60), marzo -> m=89."""

    def test_longitud_b_menos_a(self):
        n = 40
        fechas = fechas_desde(dt.date(2020, 1, 1), n)
        out = c._motor_mensual(fechas, panel_constante(("S0",), n), None, 1, n, ("S0",),
                               lambda p, tp, m: [1.0], 0.001, 0.005, 5)
        assert len(out) == n - 1

    def test_coste_de_turnover_exacto_en_el_dia_de_ejecucion(self):
        # Precios planos y tbill 0: todo retorno es coste. Ejecucion en t=31; turnover desde
        # caja = 0.6 + 0.4 = 1.0 -> coste 0.001.
        n = 60
        fechas = fechas_desde(dt.date(2020, 1, 1), n)
        out = c._motor_mensual(fechas, panel_constante(("S0", "S1"), n), None, 1, n, ("S0", "S1"),
                               lambda p, tp, m: [0.6, 0.4], 0.001, 0.005, 5)
        assert out[30] == pytest.approx(-0.001)  # dia 31
        for t in range(1, 60):
            if t != 31:
                assert out[t - 1] == 0.0, t

    def test_min_hist_bloquea_rebalanceos_tempranos(self):
        n = 70
        fechas = fechas_desde(dt.date(2020, 1, 1), n)
        out = c._motor_mensual(fechas, panel_constante(("S0",), n), None, 1, n, ("S0",),
                               lambda p, tp, m: [1.0], 0.001, 0.005, min_hist=50)
        assert out[30] == 0.0  # cierre de enero (m=30 < 50): no opera
        assert out[59] == pytest.approx(-0.001)  # cierre de febrero (m=59): ejecuta en t=60

    def test_turnover_con_derrape_exacto(self):
        # w=[0.5,0.5] ejecuta en t=31; S0 dobla en t=32 (precio 100 -> 200); resto plano.
        # Derrape: S0 2/3, S1 1/3; cierre de feb ejecuta en t=60: turnover = 1/3.
        n = 70
        fechas = fechas_desde(dt.date(2020, 1, 1), n)
        precios = panel_constante(("S0", "S1"), n)
        precios["S0"] = [100.0 if t <= 31 else 200.0 for t in range(n)]
        out = c._motor_mensual(fechas, precios, None, 1, n, ("S0", "S1"),
                               lambda p, tp, m: [0.5, 0.5], 0.001, 0.005, 5)
        assert out[30] == pytest.approx(-0.001)  # dia 31: coste del primer rebalanceo
        assert out[31] == pytest.approx(0.5)  # dia 32: la mitad del portafolio dobla
        assert out[59] == pytest.approx(-0.001 / 3)  # dia 60: coste del segundo rebalanceo

    def test_caja_negativa_paga_spread(self):
        # w=[2.0]: caja = -V; tbill 0 -> la deuda crece al spread diario.
        n = 60
        fechas = fechas_desde(dt.date(2020, 1, 1), n)
        out = c._motor_mensual(fechas, panel_constante(("S0",), n), {"TBILL": [0.0] * n},
                               1, n, ("S0",), lambda p, tp, m: [2.0], 0.001, 0.005, 5)
        # dia 31: coste del turnover 2.0 y spread del dia sobre la deuda neta (-0.998)
        assert out[30] == pytest.approx(-0.002 - 0.998 * (0.005 / 252))
        # dia 32: spread sobre la deuda, que crece con el propio spread (rel=1e-3 absorbe el detalle)
        assert out[31] == pytest.approx(-0.005 / 252, rel=1e-3)

    def test_caja_positiva_remunera_tbill(self):
        n = 60
        fechas = fechas_desde(dt.date(2020, 1, 1), n)
        tbill = 0.0252  # 0.0001 diario
        out = c._motor_mensual(fechas, panel_constante(("S0",), n), {"TBILL": [tbill] * n},
                               1, n, ("S0",), lambda p, tp, m: [0.5], 0.001, 0.005, 5)
        assert out[0] == pytest.approx(0.0001)  # dia 1: todo caja remunerada
        # dia 31: coste 0.0005 y luego media caja remunerada: (1-0.0005)*(1+0.00005)-1
        assert out[30] == pytest.approx((1 - 0.0005) * (1 + 0.00005) - 1)
        # dia 32: la caja (casi la mitad) remunera; el derrape del dia 31 la deja en ~0.50005
        assert out[31] == pytest.approx(0.5 * 0.0001, rel=1e-3)

    def test_pesos_fn_recibe_tipos_y_el_cierre_exacto(self):
        n = 70
        fechas = fechas_desde(dt.date(2020, 1, 1), n)
        recibidos = []

        def pesos(p, tp, m):
            recibidos.append(m)
            assert tp is not None and tp["TBILL"][m] == 0.02
            return [1.0]

        c._motor_mensual(fechas, panel_constante(("S0",), n), {"TBILL": [0.02] * n},
                         1, n, ("S0",), pesos, 0.001, 0.005, 5)
        assert recibidos == [30, 59]  # senal en el cierre del mes, ni un dia antes ni despues

    def test_min_hist_en_el_borde_incluye(self):
        n = 60
        fechas = fechas_desde(dt.date(2020, 1, 1), n)
        out = c._motor_mensual(fechas, panel_constante(("S0",), n), None, 1, n, ("S0",),
                               lambda p, tp, m: [1.0], 0.001, 0.005, min_hist=30)
        assert out[30] == pytest.approx(-0.001)  # m = 30 = min_hist: opera

    def test_pesos_efectivos_al_dia_siguiente(self):
        # Convencion declarada: senal con datos <= m, pesos efectivos desde m+1 (se gana el
        # retorno de m+1 con los pesos nuevos). S0 salta de 100 a 200 en el dia 31.
        n = 60
        fechas = fechas_desde(dt.date(2020, 1, 1), n)
        precios = panel_constante(("S0",), n)
        precios["S0"] = [100.0 if t <= 30 else 200.0 for t in range(n)]
        out = c._motor_mensual(fechas, precios, None, 1, n, ("S0",),
                               lambda p, tp, m: [1.0], 0.0, 0.005, 5)
        assert out[29] == 0.0  # dia 30: aun todo caja
        assert out[30] == pytest.approx(1.0)  # dia 31: el salto se gana con w=1


class TestCandidatasPublicas:
    def _panel8(self, n=1000):
        precios = {s: pat(s, n, 0.002, -0.001) for s in c.ETFS_8}
        return fechas_desde(dt.date(2019, 1, 1), n), precios

    def test_metadatos(self):
        a, b, bench = c.hmp04_erc_filtro12m(), c.hmp09_erc_filtro12m_vol10(), c.benchmark_spy_vol10()
        assert (a.nombre, a.n_pruebas, a.warmup, a.es_benchmark) == ("hmp04_erc_filtro12m", 86, 253, False)
        assert (b.nombre, b.n_pruebas, b.warmup) == ("hmp09_erc_filtro12m_vol10", 213, 253)
        assert (bench.nombre, bench.warmup, bench.es_benchmark) == ("benchmark_spy_vol10", 127, True)

    def test_hmp04_longitud_y_causalidad(self):
        fechas, precios = self._panel8()
        cand = c.hmp04_erc_filtro12m()
        out = cand.funcion(fechas, precios, None, cand.warmup, 1000)
        assert len(out) == 1000 - cand.warmup
        corto = cand.funcion(fechas[:600], {s: v[:600] for s, v in precios.items()}, None,
                             cand.warmup, 600)
        assert corto == out[:600 - cand.warmup]  # truncar el panel no cambia el pasado

    def test_hmp09_longitud(self):
        fechas, precios = self._panel8()
        cand = c.hmp09_erc_filtro12m_vol10()
        assert len(cand.funcion(fechas, precios, None, cand.warmup, 1000)) == 1000 - cand.warmup

    def test_benchmark_longitud(self):
        fechas, precios = self._panel8()
        bench = c.benchmark_spy_vol10()
        assert len(bench.funcion(fechas, precios, None, bench.warmup, 1000)) == 1000 - bench.warmup

    def test_lote_integra_candidatas_y_benchmark(self):
        fechas, precios = self._panel8()
        tipos = {"TBILL": [0.02] * 1000}
        res = run_lote([c.hmp04_erc_filtro12m(), c.hmp09_erc_filtro12m_vol10(),
                        c.benchmark_spy_vol10()], fechas, precios, tipos, holdout=40)
        filas = {r["nombre"]: r for r in res["candidatas"]}
        assert filas["hmp04_erc_filtro12m"]["estado"] == "ok"
        assert filas["hmp09_erc_filtro12m_vol10"]["estado"] == "ok"
        assert filas["benchmark_spy_vol10"]["estado"] == "ok"
        # 86 + 213 declaradas por los autores + 1 benchmark: desde #10862
        # las previas entran en el contador del DSR (fuera inflaban el DSR).
        assert res["contador_total"] == 300
        assert filas["hmp04_erc_filtro12m"]["delta_sharpe_vs_benchmark"] is not None

    def _primer_dia_invertido(self, fechas, min_hist, b):
        m = next(x for x in c._fines_de_mes(fechas, b) if x >= min_hist)
        return m + 1  # ejecucion al dia siguiente del cierre

    def test_hmp04_con_tbill_alto_se_va_a_caja(self):
        # T-bill 50 %: ninguna subida del 13 % lo bate -> todo caja remunerada al 50 %.
        fechas, precios = self._panel8()
        tipos = {"TBILL": [0.50] * 1000}
        cand = c.hmp04_erc_filtro12m()
        out = cand.funcion(fechas, precios, tipos, cand.warmup, 1000)
        assert out[0] == pytest.approx(0.50 / 252)
        assert out[-1] == pytest.approx(0.50 / 252)
        assert all(x == pytest.approx(0.50 / 252) for x in out)

    def test_hmp09_con_tbill_alto_se_va_a_caja(self):
        fechas, precios = self._panel8()
        cand = c.hmp09_erc_filtro12m_vol10()
        out = cand.funcion(fechas, precios, {"TBILL": [0.50] * 1000}, cand.warmup, 1000)
        assert all(x == pytest.approx(0.50 / 252) for x in out)

    def test_hmp09_apalancamiento_al_tope_exacto(self):
        # 8 activos identicos pat(0.002,-0.001): sigma_d 0.0015 -> sigma_a ~2,38 % -> k = 2 (tope).
        fechas, precios = self._panel8()
        tbill = 0.02
        cand = c.hmp09_erc_filtro12m_vol10()
        out = cand.funcion(fechas, precios, {"TBILL": [tbill] * 1000}, cand.warmup, 1000)
        # Dia de ejecucion (sin derrape previo): R = (1 - coste*turnover) * (1 + 2*r - rc) - 1
        t0 = self._primer_dia_invertido(fechas, c.N_COV, 1000)
        rc = (tbill + 0.005) / 252  # prestamo: T-bill + spread
        r_t = 0.002 if (t0 - 1) % 2 == 0 else -0.001
        assert out[t0 - cand.warmup] == pytest.approx((1 - 0.001 * 2.0) * (1 + 2 * r_t - rc) - 1)

    def test_hmp09_sin_tope_objetivo_vol_exacto(self):
        # pat(0.03,-0.02): sigma_d 0.025 -> sigma_a ~39,7 % -> k = 0.10/sigma_a < 2 (sin tope).
        n = 1000
        fechas = fechas_desde(dt.date(2019, 1, 1), n)
        precios = {s: pat(s, n, 0.03, -0.02) for s in c.ETFS_8}
        tbill = 0.02
        cand = c.hmp09_erc_filtro12m_vol10()
        out = cand.funcion(fechas, precios, {"TBILL": [tbill] * n}, cand.warmup, n)
        k = 0.10 / (0.025 * math.sqrt(252))
        assert k < 2.0
        t0 = self._primer_dia_invertido(fechas, c.N_COV, n)
        r_t = 0.03 if (t0 - 1) % 2 == 0 else -0.02
        esperado = (1 - 0.001 * k) * (1 + k * r_t + (1 - k) * tbill / 252) - 1
        assert out[t0 - cand.warmup] == pytest.approx(esperado)

    def test_benchmark_objetivo_vol_exacto(self):
        # SPY pat(0.02,-0.02): sigma_d 0.02 -> sigma_a ~31,75 % -> k = 0.31496 < 1.
        n = 1000
        fechas = fechas_desde(dt.date(2019, 1, 1), n)
        precios = {"SPY": pat("SPY", n, 0.02, -0.02)}
        tbill = 0.02
        bench = c.benchmark_spy_vol10()
        out = bench.funcion(fechas, precios, {"TBILL": [tbill] * n}, bench.warmup, n)
        k = 0.10 / (0.02 * math.sqrt(252))
        assert k < 1.0
        t0 = self._primer_dia_invertido(fechas, c.N_VOL, n)
        r_t = 0.02 if (t0 - 1) % 2 == 0 else -0.02
        esperado = (1 - 0.001 * k) * (1 + k * r_t + (1 - k) * tbill / 252) - 1
        assert out[t0 - bench.warmup] == pytest.approx(esperado)

    def test_lote_detecta_longitud_invalida(self):
        fechas, precios = self._panel8()
        from app.services.strategy_lab_lote import Candidata
        def mal(f, p, tp, a, b):
            return [1.0] * (b - a - 1)
        res = run_lote([Candidata("mal", mal), c.hmp04_erc_filtro12m()],
                       fechas, precios, None, holdout=40)
        filas = {r["nombre"]: r for r in res["candidatas"]}
        assert filas["mal"]["estado"] == "retornos_no_validos"


class TestDeclaracionesA2:
    """Reservas de auditoria: ventana exacta del filtro 12m, umbral T-bill, universo y avisos."""

    def _panel_filtro(self, n: int, ret12m: float, tbill: float = 0.02):
        """Un solo activo con retorno 12m exacto ``ret12m`` en el dia m = n - 2 (cierre de mes)."""
        fechas = fechas_desde(dt.date(2020, 1, 1), n)
        m = n - 2
        px = [100.0] * n
        for i in range(m - c.N_FILTRO + 1, n):
            px[i] = px[m - c.N_FILTRO] * (1 + ret12m)
        precios = {"SPY": px}
        tipos = {"TBILL": [tbill] * n}
        return fechas, precios, tipos, m

    def test_filtro_ventana_exacta_dia_inicial(self):
        # ret12m = 5 % > T-bill: con la ventana correcta [m-252, m] el activo entra;
        # el mutante [m-251, m] (precios[m-N+1]) mediria ~0 % y lo echaria a caja.
        n = 300
        fechas, precios, tipos, m = self._panel_filtro(n, 0.05)
        w = c._pesos_erc_filtro(precios, tipos, ("SPY",), m, None, 1.0)
        assert w == [1.0]

    def test_filtro_tbill_intermedio_calibra_umbral(self):
        # T-bill 3 %: un activo al 2 % (bate al mutante con T-bill=0, no al correcto) va a caja.
        n = 300
        fechas, precios, tipos, m = self._panel_filtro(n, 0.02, tbill=0.03)
        w = c._pesos_erc_filtro(precios, tipos, ("SPY",), m, None, 1.0)
        assert w == [0.0]
        # Y el umbral exacto: r_tb_12m = 252 * (0,03/252) = 0,03; un 3,5 % si entra.
        fechas, precios, tipos, m = self._panel_filtro(n, 0.035, tbill=0.03)
        w = c._pesos_erc_filtro(precios, tipos, ("SPY",), m, None, 1.0)
        assert w == [1.0]

    def test_universo_8_etfs_composicion_exacta(self):
        assert c.ETFS_8 == ("SPY", "EFA", "EEM", "VNQ", "TLT", "IEF", "GLD", "DBC")
        assert "AGG" not in c.ETFS_8

    def test_avisos_declarados_llegan_al_resultado(self):
        n = 600
        fechas = fechas_desde(dt.date(2020, 1, 1), n)
        precios = panel_constante(c.ETFS_8, n)
        tipos = {"TBILL": [0.02] * n}
        res = run_lote([c.hmp04_erc_filtro12m(), c.hmp09_erc_filtro12m_vol10(),
                        c.benchmark_spy_vol10()], fechas, precios, tipos, holdout=100)
        filas = {r["nombre"]: r for r in res["candidatas"]}
        assert c.AVISO_SUPERVIVENCIA in filas["hmp04_erc_filtro12m"]["avisos"]
        assert c.AVISO_SELECCION_PREVIA.format(n=86) in filas["hmp04_erc_filtro12m"]["avisos"]
        assert c.AVISO_SELECCION_PREVIA.format(n=213) in filas["hmp09_erc_filtro12m_vol10"]["avisos"]
        # Desde #10862 el benchmark declara que es referencia sin DSR propio.
        assert filas["benchmark_spy_vol10"]["avisos"] == [
            c.AVISO_SUPERVIVENCIA,
            "Benchmark de referencia: sin veredicto DSR propio.",
        ]


class TestTurnoverAnual:
    """Rotacion anualizada: suma del turnover de rebalanceos ejecutados en [a, b) * 252 / (b - a)."""

    def test_frontera_ejecucion_en_dia_a(self):
        # Cierre de mes en a-1: el rebalanceo se ejecuta en t = a y su turnover cuenta.
        fechas = fechas_desde(dt.date(2019, 12, 31), 400)  # 31 ene 2020 = indice 31
        precios = panel_constante(("S0",), 400)
        a = 32
        rot = c._turnover_anual(fechas, precios, None, a, 400, ("S0",),
                                lambda p, tp, m: [1.0], 0.001, 0.005, 30)
        assert rot == pytest.approx(1.0 * 252 / (400 - a), rel=1e-12)

    def test_sin_rebalanceos_rotacion_cero(self):
        fechas = fechas_desde(dt.date(2019, 12, 31), 400)
        precios = panel_constante(("S0",), 400)
        rot = c._turnover_anual(fechas, precios, None, 32, 400, ("S0",),
                                lambda p, tp, m: [0.0], 0.001, 0.005, 30)
        assert rot == 0.0

    def test_tbill_mueve_el_turnover_medido(self):
        # Pesos 0,5 constantes: la caja crece al T-bill y el rebalanceo de febrero recompra.
        fechas = fechas_desde(dt.date(2020, 1, 15), 60)  # cierres: 31 ene (16), 29 feb (45)
        precios = panel_constante(("S0",), 60)
        tipos = {"TBILL": [0.02] * 60}
        a, b = 17, 60
        rot = c._turnover_anual(fechas, precios, tipos, a, b, ("S0",),
                                lambda p, tp, m: [0.5], 0.001, 0.005, 1)
        r = 0.02 / 252
        t2 = 0.5 - 1.0 / (1.0 + (1.0 + r) ** 29)  # drift de la caja entre ejecuciones
        esperado = (0.5 + t2) * 252 / (b - a)
        assert rot == pytest.approx(esperado, rel=1e-9)
        # Con tipos None la caja no crece: el segundo rebalanceo no tiene turnover.
        rot_sin = c._turnover_anual(fechas, precios, None, a, b, ("S0",),
                                    lambda p, tp, m: [0.5], 0.001, 0.005, 1)
        assert rot_sin == pytest.approx(0.5 * 252 / (b - a), rel=1e-9)

    def test_hmp04_panel_plano_todo_a_caja(self):
        # Con precios planos y T-bill 0,02 ningun activo bate al T-bill: pesos 0, turnover 0.
        n = 600
        fechas = fechas_desde(dt.date(2020, 1, 1), n)
        precios = panel_constante(c.ETFS_8, n)
        tipos = {"TBILL": [0.02] * n}
        cand = c.hmp04_erc_filtro12m()
        assert cand.turnover_fn(fechas, precios, tipos, cand.warmup, 500) == 0.0
        assert cand.coste_lado == 0.001

    def test_benchmark_despliegue_inicial_exacto(self):
        # SPY plano: k = 1, un unico rebalanceo con turnover 1 (desde caja) y despues 0.
        n = 600
        fechas = fechas_desde(dt.date(2020, 1, 1), n)
        precios = panel_constante(("SPY",), n)
        tipos = {"TBILL": [0.02] * n}
        bench = c.benchmark_spy_vol10()
        rot = bench.turnover_fn(fechas, precios, tipos, bench.warmup, 500)
        assert rot == pytest.approx(1.0 * 252 / (500 - bench.warmup), rel=1e-12)

    def test_lote_expone_rotacion_y_equilibrio(self):
        n = 600
        fechas = fechas_desde(dt.date(2020, 1, 1), n)
        precios = panel_constante(c.ETFS_8, n)
        tipos = {"TBILL": [0.02] * n}
        res = run_lote([c.hmp04_erc_filtro12m(), c.hmp09_erc_filtro12m_vol10(),
                        c.benchmark_spy_vol10()],
                       fechas, precios, tipos, holdout=100)
        filas = {r["nombre"]: r for r in res["candidatas"]}
        assert filas["hmp04_erc_filtro12m"]["rotacion_anual"] == 0.0
        assert filas["hmp09_erc_filtro12m_vol10"]["rotacion_anual"] == 0.0
        assert filas["hmp09_erc_filtro12m_vol10"]["coste_equilibrio_bp_lado"] is None
        assert filas["benchmark_spy_vol10"]["rotacion_anual"] == pytest.approx(
            1.0 * 252 / (500 - 127), rel=1e-9)
        # Rotacion de hmp04 (0) no supera a la del benchmark: equilibrio no finito.
        assert filas["hmp04_erc_filtro12m"]["coste_equilibrio_bp_lado"] is None
        assert ("La rotacion no supera a la del benchmark: no hay coste de equilibrio finito."
                in filas["hmp04_erc_filtro12m"]["avisos"])


class TestTurnoverFactoriasTipos:
    """El turnover_fn de cada factoria pasa los tipos al motor (mutantes tipos=None)."""

    def _panel_dos_tendencias(self, n):
        precios = panel_constante(c.ETFS_8, n)
        tendencia = [100.0 * 1.001 ** i for i in range(n)]
        precios["SPY"] = list(tendencia)
        precios["EFA"] = list(tendencia)
        return precios

    @pytest.mark.parametrize("factoria", [c.hmp04_erc_filtro12m, c.hmp09_erc_filtro12m_vol10])
    def test_tbill_cambia_rotacion(self, factoria):
        n = 400
        fechas = fechas_desde(dt.date(2020, 1, 1), n)
        precios = self._panel_dos_tendencias(n)
        cand = factoria()
        con = cand.turnover_fn(fechas, precios, {"TBILL": [0.10] * n}, cand.warmup, n)
        sin = cand.turnover_fn(fechas, precios, None, cand.warmup, n)
        assert con != sin

    def test_tbill_cambia_rotacion_benchmark(self):
        n = 400
        fechas = fechas_desde(dt.date(2020, 1, 1), n)
        precios = {"SPY": pat("SPY", n, 0.02, -0.02)}
        bench = c.benchmark_spy_vol10()
        con = bench.turnover_fn(fechas, precios, {"TBILL": [0.10] * n}, bench.warmup, n)
        sin = bench.turnover_fn(fechas, precios, None, bench.warmup, n)
        assert con != sin

    @pytest.mark.parametrize("factoria", [c.hmp04_erc_filtro12m, c.hmp09_erc_filtro12m_vol10,
                                          c.benchmark_spy_vol10])
    def test_coste_lado_editable_llega_a_la_candidata(self, factoria):
        assert factoria(coste=0.003).coste_lado == 0.003
        assert factoria().coste_lado == 0.001


class TestCachePesosErc:
    def test_cache_exacta_y_sin_envenenar(self):
        # La memoizacion por huella de ventana no cambia los pesos: repetir
        # la llamada devuelve lo mismo, mutar lo devuelto no envenena la
        # cache y unos datos corregidos (otra huella) recalculan.
        n = 400
        precios = {s: pat(s, n, 0.02, -0.01) for s in c.ETFS_8}
        tipos = {"TBILL": [0.03] * n}
        w1 = c._pesos_erc_filtro(precios, tipos, c.ETFS_8, 300, None, 1.0)
        w1[0] = 999.0
        w2 = c._pesos_erc_filtro(precios, tipos, c.ETFS_8, 300, None, 1.0)
        assert w2[0] != 999.0
        assert sum(w2) == pytest.approx(1.0)
        corregidos = {s: list(v) for s, v in precios.items()}
        corregidos["SPY"][300] *= 1.5
        w3 = c._pesos_erc_filtro(corregidos, tipos, c.ETFS_8, 300, None, 1.0)
        assert w3 != w2
