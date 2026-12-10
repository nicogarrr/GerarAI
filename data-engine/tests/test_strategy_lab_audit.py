"""Auditoria del Laboratorio (PR-B): drawdown con duracion, regimenes causales, mercado y retraso extra."""

from __future__ import annotations

import datetime as dt
import math

import pytest

from app.services import strategy_lab_audit as au
from app.services import strategy_lab_candidatas as cand
from app.services import strategy_lab_lote as lote

TR = 252


def _niveles(rets, base=100.0):
    p = [base]
    for r in rets:
        p.append(p[-1] * (1 + r))
    return p


# ---------------------------------------------------------------- drawdown
def test_dd_vacio_es_nd():
    assert au.dd_detalle([]) == {
        "dd_max": None,
        "dur_max_sesiones": None,
        "dur_actual_sesiones": None,
        "recuperado": None,
    }


def test_dd_solo_sube_no_tiene_drawdown_ni_duracion():
    d = au.dd_detalle([0.01, 0.02, 0.0, 0.01])
    assert d == {"dd_max": 0.0, "dur_max_sesiones": 0, "dur_actual_sesiones": 0, "recuperado": True}


def test_dd_duracion_max_y_actual_exactas():
    # niveles: .9 .945 .99225 1.0419(nuevo maximo) 1.0210 -> bajo agua 3 sesiones, recupera, vuelve a caer 1
    d = au.dd_detalle([-0.1, 0.05, 0.05, 0.05, -0.02])
    assert d["dd_max"] == pytest.approx(-0.1)
    assert d["dur_max_sesiones"] == 3 and d["dur_actual_sesiones"] == 1 and d["recuperado"] is False


def test_dd_recuperado_si_acaba_en_maximo_y_empate_con_el_pico_cuenta_como_recuperado():
    assert au.dd_detalle([-0.1, 0.1111111111111111])["recuperado"] is True
    assert au.dd_detalle([-0.1, 0.05])["recuperado"] is False


def test_dd_la_peor_caida_no_es_la_ultima():
    d = au.dd_detalle([-0.3, 0.5, -0.1])
    assert d["dd_max"] == pytest.approx(-0.3)
    assert d["dur_max_sesiones"] == 1


# ---------------------------------------------------------------- regimen
def test_etiqueta_none_sin_historia_y_definida_desde_200():
    spy = _niveles([0.001] * 400)
    assert au.etiqueta_regimen(spy, 199) is None
    assert au.etiqueta_regimen(spy, 200) is not None


def test_etiqueta_alcista_vol_baja_y_bajista():
    sube = _niveles([0.001] * 300)
    baja = _niveles([-0.001] * 300)
    assert au.etiqueta_regimen(sube, 250) == ("alcista", "vol_baja")
    assert au.etiqueta_regimen(baja, 250) == ("bajista", "vol_baja")


def test_etiqueta_vol_alta_por_encima_del_umbral():
    rets = [0.03 if i % 2 == 0 else -0.03 for i in range(300)]
    assert au.etiqueta_regimen(_niveles(rets), 250)[1] == "vol_alta"


def test_etiqueta_umbral_de_vol_es_estricto():
    # +-x alterno: pstdev = x; vol anual = x * sqrt(252). Con x = umbral/sqrt(252) no supera el umbral.
    x = 0.20 / math.sqrt(TR)
    rets = [x if i % 2 == 0 else -x for i in range(300)]
    spy = _niveles(rets)
    assert au.etiqueta_regimen(spy, 250)[1] == "vol_baja"
    x2 = x * 1.01
    rets2 = [x2 if i % 2 == 0 else -x2 for i in range(300)]
    assert au.etiqueta_regimen(_niveles(rets2), 250)[1] == "vol_alta"


def test_etiqueta_tendencia_igual_a_la_media_es_bajista():
    spy = [100.0] * 300
    assert au.etiqueta_regimen(spy, 250)[0] == "bajista"


def test_etiqueta_es_causal_no_mira_t_ni_despues():
    spy = _niveles([0.001] * 300)
    base = au.etiqueta_regimen(spy, 250)
    alterado = list(spy)
    for i in range(250, 300):
        alterado[i] = 1e9
    assert au.etiqueta_regimen(alterado, 250) == base


def test_por_regimen_frontera_125_126():
    nombres = ("x",)
    rets125 = [0.001 if i % 2 else -0.0005 for i in range(125)]
    rets126 = [0.001 if i % 2 else -0.0005 for i in range(126)]
    assert au._por_regimen(rets125, ["x"] * 125, nombres)["x"] == {"n": 125, "estado": "muestra_insuficiente"}
    out = au._por_regimen(rets126, ["x"] * 126, nombres)["x"]
    assert out["estado"] == "ok" and out["n"] == 126 and out["sharpe"] is not None


def test_por_regimen_solo_cuenta_su_etiqueta():
    rets = [0.001] * 126 + [-0.001] * 130
    etiq = ["a"] * 126 + ["b"] * 130 + [None] * 0
    out = au._por_regimen(rets, etiq, ("a", "b", "c"))
    assert (
        out["a"]["n"] == 126
        and out["b"]["n"] == 130
        and out["c"] == {"n": 0, "estado": "muestra_insuficiente"}
    )
    assert out["a"]["retorno_anual_aritmetico"] == pytest.approx(0.001 * TR)
    assert out["b"]["retorno_anual_aritmetico"] == pytest.approx(-0.001 * TR)


def test_regimenes_cuenta_dias_sin_etiqueta_y_sin_cifras_donde_no_hay_muestra():
    spy = _niveles([0.001] * 500)
    rets = [0.0005 if i % 2 else -0.0002 for i in range(150)]
    out = au.regimenes(rets, spy, 100)  # dias 100..249: los < 200 no se etiquetan
    assert out["n_sin_etiqueta"] == 100 and out["min_sesiones"] == 126
    assert (
        out["tendencia"]["alcista"]["estado"] == "muestra_insuficiente"
        and out["tendencia"]["alcista"]["n"] == 50
    )
    assert "sharpe" not in out["tendencia"]["alcista"] and "sin calibrar" in out["definicion"]


def test_regimenes_clasifica_por_dia_con_a_desplazado():
    spy = _niveles([0.001] * 200 + [-0.01] * 200 + [0.002] * 300)
    rets = [0.001] * 300
    out = au.regimenes(rets, spy, 250)
    assert out["n_sin_etiqueta"] == 0
    assert out["tendencia"]["alcista"]["n"] + out["tendencia"]["bajista"]["n"] == 300
    assert out["volatilidad"]["vol_baja"]["n"] + out["volatilidad"]["vol_alta"]["n"] == 300
    assert out["tendencia"]["bajista"]["n"] > 0 and out["tendencia"]["alcista"]["n"] > 0


# ---------------------------------------------------------------- mercado
def test_mercado_es_spy_comprado_y_mantenido_en_el_tramo():
    rets = [0.002 if i % 2 else -0.001 for i in range(300)]
    spy = _niveles(rets)  # spy[t]/spy[t-1]-1 = rets[t-1]
    m = au.mercado(spy, 100, 300)
    assert m["nombre"] == au.MERCADO_NOMBRE and m["n"] == 200
    esperado = [rets[t - 1] for t in range(100, 300)]
    assert m["retorno_anual_aritmetico"] == pytest.approx(sum(esperado) / 200 * TR)
    assert m["dd_max"] <= 0 and m["sharpe"] is not None


def test_vs_mercado_delta_y_bate():
    spy = _niveles([0.002 if i % 2 else -0.001 for i in range(300)])
    mejor = [0.004 if i % 2 else -0.001 for i in range(200)]
    peor = [0.001 if i % 2 else -0.001 for i in range(200)]
    v1, v2 = au.vs_mercado(mejor, spy, 100, 300), au.vs_mercado(peor, spy, 100, 300)
    assert v1["bate_mercado"] is True and v1["delta_sharpe"] > 0
    assert v2["bate_mercado"] is False and v2["delta_sharpe"] < 0


def test_vs_mercado_sin_sharpe_es_nd_no_cero():
    spy = _niveles([0.002 if i % 2 else -0.001 for i in range(300)])
    v = au.vs_mercado([0.001] * 200, spy, 100, 300)  # serie constante: Sharpe N/D
    assert v["delta_sharpe"] is None and v["bate_mercado"] is None
    plano = au.vs_mercado([0.001 if i % 2 else -0.001 for i in range(200)], [100.0] * 300, 100, 300)
    assert plano["delta_sharpe"] is None and plano["bate_mercado"] is None


# ---------------------------------------------------------------- retraso
def test_retraso_no_declarado():
    r = au.retraso([0.001] * 300, None)
    assert r["estado"] == "no_declarado" and "no declara" in r["nota"]


def test_retraso_ok_delta_es_retraso_menos_base():
    base = [0.003 if i % 2 else -0.001 for i in range(300)]
    peor = [0.0015 if i % 2 else -0.001 for i in range(300)]
    r = au.retraso(base, peor)
    assert r["estado"] == "ok" and r["dias_extra"] == 1
    assert (
        r["delta_sharpe"] == pytest.approx(r["sharpe_retraso"] - r["sharpe_base"]) and r["delta_sharpe"] < 0
    )
    assert r["metricas"]["n"] == 300 and "dd_max" in r


def test_retraso_sharpe_nd_da_delta_nd():
    base = [0.003 if i % 2 else -0.001 for i in range(300)]
    assert au.retraso(base, [0.001] * 300)["delta_sharpe"] is None
    assert au.retraso([0.001] * 300, base)["delta_sharpe"] is None


# ---------------------------------------------------------------- motor con retraso
def _fechas(n):
    d0 = dt.date(2020, 1, 1)
    return [d0 + dt.timedelta(days=i) for i in range(n)]


def test_motor_retraso_desplaza_la_ejecucion_un_dia_con_la_misma_senal():
    n = 60
    precios = [100.0] * n
    for t in range(31, n):
        precios[t] = 110.0  # salto de +10 % el dia 31 (el dia de ejecucion sin retraso)
    llamadas0, llamadas1 = [], []

    def pf(lista):
        def f(p, tp, m):
            lista.append(m)
            return [1.0]

        return f

    r0 = cand._motor_mensual(_fechas(n), {"S0": precios}, None, 1, n, ("S0",), pf(llamadas0), 0.0, 0.0, 5)
    r1 = cand._motor_mensual(
        _fechas(n), {"S0": precios}, None, 1, n, ("S0",), pf(llamadas1), 0.0, 0.0, 5, retraso=1
    )
    assert r0[30] == pytest.approx(0.10)  # t=31: ya invertido al cierre del dia 30
    assert r1[30] == pytest.approx(0.0)  # con retraso se invierte desde t=32: se pierde el salto
    assert llamadas0[0] == 30 and llamadas1[0] == 30  # la senal sigue siendo la del cierre del dia 30
    assert cand.RETRASO_EXTRA == 1
    assert len(r0) == len(r1) == n - 1


def test_motor_retraso_cero_es_el_comportamiento_de_siempre():
    n = 90
    precios = _niveles([0.001 if i % 3 else -0.002 for i in range(n - 1)])
    f = lambda p, tp, m: [1.0]  # noqa: E731
    a = cand._motor_mensual(_fechas(n), {"S0": precios}, None, 1, n, ("S0",), f, 0.001, 0.005, 5)
    b = cand._motor_mensual(_fechas(n), {"S0": precios}, None, 1, n, ("S0",), f, 0.001, 0.005, 5, retraso=0)
    assert a == b


@pytest.mark.parametrize(
    "fabrica", [cand.hmp04_erc_filtro12m, cand.hmp09_erc_filtro12m_vol10, cand.benchmark_spy_vol10]
)
def test_las_tres_candidatas_declaran_variante_con_retraso(fabrica):
    assert callable(fabrica().funcion_retraso)


# ---------------------------------------------------------------- integracion en el lote
N = 2000


def _panel():
    p = {"SPY": _niveles([0.0008 if i % 2 else -0.0004 for i in range(N - 1)])}
    p["S1"] = _niveles([0.0006 if i % 2 else -0.0003 for i in range(N - 1)])
    return list(range(N)), p


def _f(sym):
    def f(fechas, precios, tipos, a, b):
        p = precios[sym]
        return [p[t] / p[t - 1] - 1 for t in range(a, b)]

    return f


def _fr_constante(valor):
    def f(fechas, precios, tipos, a, b):
        return [valor if i % 2 else -valor / 2 for i in range(b - a)]

    return f


def test_lote_adjunta_auditoria_sin_tocar_el_contador():
    fechas, precios = _panel()
    base = lote.run_lote([lote.Candidata("c", _f("S1"), n_pruebas=3, warmup=250)], fechas, precios)
    con = lote.run_lote(
        [lote.Candidata("c", _f("S1"), n_pruebas=3, warmup=250, funcion_retraso=_fr_constante(0.0002))],
        fechas,
        precios,
    )
    assert base["contador_total"] == con["contador_total"] == 3
    assert base["candidatas"][0]["dsr"] == con["candidatas"][0]["dsr"]
    aud = con["candidatas"][0]["auditoria"]
    assert set(aud) == {"drawdown", "regimenes", "vs_mercado", "retraso"}
    assert aud["retraso"]["estado"] == "ok" and aud["vs_mercado"]["mercado"]["nombre"] == au.MERCADO_NOMBRE
    assert aud["vs_mercado"]["mercado"]["n"] == (N - 504) - 250
    assert aud["regimenes"]["n_sin_etiqueta"] == 0 and aud["drawdown"]["dd_max"] <= 0
    assert base["candidatas"][0]["auditoria"]["retraso"]["estado"] == "no_declarado"


def test_lote_sin_spy_avisa_y_deja_regimenes_y_mercado_en_nd():
    fechas, precios = _panel()
    out = lote.run_lote([lote.Candidata("c", _f("S1"), warmup=250)], fechas, {"S1": precios["S1"]})
    aud = out["candidatas"][0]["auditoria"]
    assert aud["regimenes"] is None and aud["vs_mercado"] is None and "Sin SPY" in aud["nota"]
    assert aud["drawdown"]["dd_max"] is not None


def test_lote_retraso_que_falla_se_etiqueta_sin_romper_el_lote():
    fechas, precios = _panel()

    def boom(*a):
        raise RuntimeError("fallo")

    def corta(fechas, precios, tipos, a, b):
        return [0.001]

    def nan(fechas, precios, tipos, a, b):
        return [float("nan")] * (b - a)

    out = lote.run_lote(
        [
            lote.Candidata("a", _f("S1"), warmup=250, funcion_retraso=boom),
            lote.Candidata("b", _f("S1"), warmup=250, funcion_retraso=corta),
            lote.Candidata("c", _f("S1"), warmup=250, funcion_retraso=nan),
        ],
        fechas,
        precios,
    )
    est = {r["nombre"]: r["auditoria"]["retraso"] for r in out["candidatas"]}
    assert est["a"]["estado"] == "error" and "RuntimeError: fallo" in est["a"]["nota"]
    assert est["b"]["estado"] == "retornos_no_validos" and est["c"]["estado"] == "retornos_no_validos"
    assert all(r["metricas"] is not None for r in out["candidatas"])


def test_candidata_no_viable_no_tiene_auditoria():
    fechas, precios = _panel()
    out = lote.run_lote([lote.Candidata("c", _f("S1"), warmup=N)], fechas, precios)
    assert out["candidatas"][0]["auditoria"] is None


def test_veredicto_guarda_la_auditoria_tal_cual():
    from app.services import strategy_lab_runner as rn

    aud = {"drawdown": {"dd_max": -0.2}}
    out = rn._resultado_veredicto({"estado": "ok", "avisos": [], "auditoria": aud}, {"avisos": []})
    assert out["lote"]["auditoria"] is aud


def test_ejecutar_lote_persiste_auditoria_con_retraso_real(monkeypatch):
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session

    import app.services.strategy_lab_rag_export as rag
    from app.models.entities import Base
    from app.models.strategy_lab_verdict import StrategyLabVerdict
    from app.services import strategy_lab_runner as rn
    from tests.test_strategy_lab_runner import _sembrar

    monkeypatch.setattr(rag, "export_hook", lambda db, row: None)
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.info["tenant_id"] = 1
        _sembrar(db, 1500)
        rn.ejecutar_lote(db, 1, seed=1)
        filas = {r.strategy_key: r.raw["lote"]["auditoria"] for r in db.scalars(select(StrategyLabVerdict))}
    assert set(filas) == {"hmp04_erc_filtro12m", "hmp09_erc_filtro12m_vol10", "benchmark_spy_vol10"}
    for aud in filas.values():
        assert aud["retraso"]["estado"] == "ok" and aud["retraso"]["dias_extra"] == 1
        assert aud["regimenes"]["tendencia"] and aud["vs_mercado"]["mercado"]["n"] > 0


def test_umbral_de_vol_exacto_no_es_vol_alta(monkeypatch):
    from statistics import pstdev

    rets = [0.01 if i % 2 else -0.012 for i in range(300)]
    spy = _niveles(rets)
    r = [spy[i] / spy[i - 1] - 1 for i in range(250 - au.VOL_DIAS, 250)]
    monkeypatch.setattr(au, "VOL_UMBRAL", pstdev(r) * math.sqrt(TR))
    assert au.etiqueta_regimen(spy, 250)[1] == "vol_baja"


def test_empate_exacto_con_el_mercado_no_es_batirlo():
    spy = _niveles([0.002 if i % 2 else -0.001 for i in range(300)])
    igual = [spy[t] / spy[t - 1] - 1 for t in range(100, 300)]
    v = au.vs_mercado(igual, spy, 100, 300)
    assert v["delta_sharpe"] == 0 and v["bate_mercado"] is False


@pytest.mark.parametrize(
    "fabrica", [cand.hmp04_erc_filtro12m, cand.hmp09_erc_filtro12m_vol10, cand.benchmark_spy_vol10]
)
def test_variante_con_retraso_difiere_de_la_base_en_un_panel_real(fabrica):
    n = 700
    fechas = _fechas(n)
    precios = {
        s: [100 * (1 + 0.0004 * i * (1 + 0.1 * k) + 0.05 * math.sin(i / (7 + k))) for i in range(n)]
        for k, s in enumerate(cand.ETFS_8)
    }
    tipos = {"TBILL": [0.02] * n}
    c = fabrica()
    base = c.funcion(fechas, precios, tipos, c.warmup, n)
    con = c.funcion_retraso(fechas, precios, tipos, c.warmup, n)
    assert len(base) == len(con) == n - c.warmup and base != con


def test_tendencia_usa_el_cierre_de_t_menos_1_no_el_de_t():
    base = [100.0] * 300
    # spy[t-1] justo por debajo de la media y spy[t] muy por encima: la etiqueta debe ser bajista
    abajo = list(base)
    abajo[249] = 90.0
    abajo[250] = 1000.0
    assert au.etiqueta_regimen(abajo, 250)[0] == "bajista"
    # spy[t-1] muy por encima y spy[t] por debajo: alcista
    arriba = list(base)
    arriba[249] = 1000.0
    arriba[250] = 1.0
    assert au.etiqueta_regimen(arriba, 250)[0] == "alcista"


def test_mercado_con_a_cero_omite_la_primera_sesion_sin_cierre_previo():
    # Con a=0 no existe spy[-1] valido como base: la sesion 0 no puede entrar
    # en las metricas. Antes del arreglo se leia spy[-1] (ultimo cierre) y el
    # retorno de la primera sesion salia inventado y enorme.
    rets = [0.002 if i % 2 else -0.001 for i in range(300)]
    spy = _niveles(rets)  # spy[t]/spy[t-1]-1 = rets[t-1]
    m = au.mercado(spy, 0, 300)
    assert m["n"] == 299  # sesiones 1..299; la 0 no tiene cierre previo
    esperado = rets[:299]
    assert m["retorno_anual_aritmetico"] == pytest.approx(sum(esperado) / 299 * TR)
    assert m["dd_max"] <= 0
