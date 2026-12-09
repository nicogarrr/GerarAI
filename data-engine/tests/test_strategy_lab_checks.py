"""Registro de comprobaciones: pasa/falla/nd con valor, umbral y motivo; los fallos nunca se ocultan."""

from __future__ import annotations

import pytest

from app.services import strategy_lab_checks as ck


def _fila(**kw):
    base = {
        "estado": "ok",
        "metricas": {"n": 1},
        "dsr": {"dsr": 0.99},
        "bate_benchmark": True,
        "coste_lado": 0.001,
        "coste_equilibrio_bp_lado": 25.0,
        "auditoria": {
            "vs_mercado": {"bate_mercado": True},
            "retraso": {"estado": "ok", "sharpe_base": 1.0, "sharpe_retraso": 0.9},
            "regimenes": {
                "tendencia": {
                    "alcista": {"estado": "ok", "sharpe": 1.0},
                    "bajista": {"estado": "muestra_insuficiente", "n": 3},
                },
                "volatilidad": {
                    "vol_baja": {"estado": "ok", "sharpe": 0.5},
                    "vol_alta": {"estado": "ok", "sharpe": 0.1},
                },
            },
        },
    }
    base.update(kw)
    return base


LOTE = {"contador_total": 7, "pbo": {"pbo": 0.2}}
PRE = {"estado": "preregistrada", "sha": "ab" * 32}


def _por_id(out):
    return {i["id"]: i for i in out["items"]}


def test_todo_pasa_y_recuento():
    out = ck.comprobaciones(_fila(), LOTE, PRE)
    assert out["n_comprobaciones"] == 9 == len(out["items"])
    assert (out["n_pasa"], out["n_falla"], out["n_nd"]) == (9, 0, 0) and out["fallos"] == []
    assert out["n_variantes"] == 7 and "sin calibrar" in out["aviso"]
    assert all(i["motivo"] for i in out["items"])


def test_los_fallos_viajan_con_motivo_y_en_la_lista():
    f = _fila(dsr={"dsr": 0.3}, bate_benchmark=False, estado="no_causal", coste_equilibrio_bp_lado=5.0)
    out = ck.comprobaciones(
        f, {"contador_total": 3, "pbo": {"pbo": 0.9}}, {"estado": "exploratoria", "aviso": "x"}
    )
    por = _por_id(out)
    assert set(out["fallos"]) == {"causalidad", "prereg", "dsr", "pbo", "bench", "coste"}
    assert out["n_falla"] == 6 and out["n_pasa"] == 3 and out["n_nd"] == 0
    assert por["dsr"]["valor"] == 0.3 and por["dsr"]["umbral"] == ck.DSR_OK and "azar" in por["dsr"]["motivo"]
    assert por["pbo"]["valor"] == 0.9 and por["pbo"]["umbral"] == ck.PBO_MAX
    assert por["coste"]["valor"] == 5.0 and por["coste"]["umbral"] == pytest.approx(10.0)


def test_dsr_frontera_exacta_y_nd():
    assert _por_id(ck.comprobaciones(_fila(dsr={"dsr": ck.DSR_OK}), LOTE, PRE))["dsr"]["estado"] == "pasa"
    assert (
        _por_id(ck.comprobaciones(_fila(dsr={"dsr": ck.DSR_OK - 1e-9}), LOTE, PRE))["dsr"]["estado"]
        == "falla"
    )
    for d in (None, {"dsr": None}, "x"):
        i = _por_id(ck.comprobaciones(_fila(dsr=d), LOTE, PRE))["dsr"]
        assert i["estado"] == "nd" and i["valor"] is None


def test_pbo_frontera_exacta_y_nd():
    pbo = lambda v: _por_id(ck.comprobaciones(_fila(), {"pbo": {"pbo": v}}, PRE))["pbo"]  # noqa: E731
    assert pbo(ck.PBO_MAX)["estado"] == "pasa" and pbo(ck.PBO_MAX + 1e-9)["estado"] == "falla"
    assert pbo(0.0)["estado"] == "pasa"
    for lote in ({}, {"pbo": None}, {"pbo": {"pbo": None}}):
        assert _por_id(ck.comprobaciones(_fila(), lote, PRE))["pbo"]["estado"] == "nd"


def test_bate_none_es_nd_y_false_es_falla():
    por = _por_id(ck.comprobaciones(_fila(bate_benchmark=None), LOTE, PRE))
    assert por["bench"]["estado"] == "nd" and por["bench"]["valor"] is None
    f = _fila()
    f["auditoria"]["vs_mercado"]["bate_mercado"] = False
    p2 = _por_id(ck.comprobaciones(f, LOTE, PRE))
    assert (
        p2["mercado"]["estado"] == "falla"
        and "SPY" in p2["mercado"]["motivo"]
        and p2["mercado"]["valor"] is False
    )
    f2 = _fila(auditoria={})
    assert _por_id(ck.comprobaciones(f2, LOTE, PRE))["mercado"]["estado"] == "nd"


def test_retraso_frontera_y_nd():
    def r(sb, sr, estado="ok", nota=None):
        f = _fila()
        f["auditoria"]["retraso"] = {"estado": estado, "sharpe_base": sb, "sharpe_retraso": sr, "nota": nota}
        return _por_id(ck.comprobaciones(f, LOTE, PRE))["retraso"]

    assert r(1.0, 0.5)["estado"] == "pasa" and r(1.0, 0.4999)["estado"] == "falla"
    assert r(1.0, 0.5)["valor"] == 0.5 and r(1.0, 0.5)["umbral"] == ck.RETRASO_MIN_RATIO
    assert r(0.0, 0.5)["estado"] == "nd" and r(-1.0, 0.5)["estado"] == "nd"
    assert r(None, 0.5)["estado"] == "nd" and r(1.0, None)["estado"] == "nd"
    assert r(1.0, 0.9, estado="no_declarado", nota="sin variante")["motivo"] == "sin variante"
    assert r(1.0, 0.9, estado="error")["motivo"] == "Sin variante con retraso calculable."
    assert _por_id(ck.comprobaciones(_fila(auditoria=None), LOTE, PRE))["retraso"]["estado"] == "nd"


def test_coste_frontera_estricta_y_nd():
    def c(cstar, lado=0.001):
        return _por_id(ck.comprobaciones(_fila(coste_equilibrio_bp_lado=cstar, coste_lado=lado), LOTE, PRE))[
            "coste"
        ]

    assert c(10.0000001)["estado"] == "pasa" and c(10.0)["estado"] == "falla"
    assert c(None)["estado"] == "nd" and c(25.0, None)["estado"] == "nd"


def test_regimenes_falla_nombra_los_malos_y_nd_sin_muestra():
    def r(**regs):
        f = _fila()
        f["auditoria"]["regimenes"] = regs
        return _por_id(ck.comprobaciones(f, LOTE, PRE))["regimenes"]

    malo = r(
        tendencia={"alcista": {"estado": "ok", "sharpe": 1.0}, "bajista": {"estado": "ok", "sharpe": -0.2}},
        volatilidad={
            "vol_baja": {"estado": "ok", "sharpe": 0.0},
            "vol_alta": {"estado": "ok", "sharpe": -0.1},
        },
    )
    assert malo["estado"] == "falla" and malo["valor"] == ["bajista", "vol_alta"]
    assert "bajista, vol_alta" in malo["motivo"]
    cero = r(tendencia={"alcista": {"estado": "ok", "sharpe": 0.0}}, volatilidad={})
    assert cero["estado"] == "pasa" and cero["valor"] == []
    vacio = r(
        tendencia={
            "alcista": {"estado": "muestra_insuficiente"},
            "bajista": {"estado": "ok", "sharpe": None},
        },
        volatilidad={},
    )
    assert vacio["estado"] == "nd"
    assert (
        _por_id(ck.comprobaciones(_fila(auditoria={"regimenes": None}), LOTE, PRE))["regimenes"]["estado"]
        == "nd"
    )


def test_prereg_estados():
    p = lambda x: _por_id(ck.comprobaciones(_fila(), LOTE, x))["prereg"]  # noqa: E731
    assert p(PRE)["estado"] == "pasa" and p(PRE)["valor"] == PRE["sha"]
    assert p({"estado": "exploratoria"})["estado"] == "falla"
    assert p(None)["estado"] == "nd"


def test_causalidad_nd_si_no_hay_metricas():
    por = _por_id(ck.comprobaciones(_fila(estado="muestra_insuficiente", metricas=None), LOTE, PRE))
    assert por["causalidad"]["estado"] == "nd" and "muestra_insuficiente" in por["causalidad"]["motivo"]


def test_se_guarda_en_el_veredicto():
    from app.services import strategy_lab_runner as rn

    out = rn._resultado_veredicto(_fila(avisos=[]), {"avisos": [], **LOTE}, PRE)
    assert out["lote"]["comprobaciones"]["n_comprobaciones"] == 9


def test_umbrales_declarados_valen_lo_que_dice_el_docstring():
    assert (ck.PBO_MAX, ck.RETRASO_MIN_RATIO, ck.DSR_OK) == (0.5, 0.5, 0.95)
    pbo = lambda v: _por_id(ck.comprobaciones(_fila(), {"pbo": {"pbo": v}}, PRE))["pbo"]["estado"]  # noqa: E731
    assert (pbo(0.5), pbo(0.55)) == ("pasa", "falla")


def test_recuento_de_nd():
    out = ck.comprobaciones(_fila(dsr=None, bate_benchmark=None), {}, None)
    assert out["n_nd"] == 4 and out["n_pasa"] + out["n_falla"] + out["n_nd"] == 9
    assert sorted(i["id"] for i in out["items"] if i["estado"] == "nd") == ["bench", "dsr", "pbo", "prereg"]


def test_regimen_sin_muestra_no_cuenta_aunque_traiga_sharpe():
    f = _fila()
    f["auditoria"]["regimenes"] = {
        "tendencia": {
            "alcista": {"estado": "muestra_insuficiente", "sharpe": -1.0},
            "bajista": {"estado": "ok", "sharpe": 0.3},
        },
        "volatilidad": {},
    }
    assert _por_id(ck.comprobaciones(f, LOTE, PRE))["regimenes"]["estado"] == "pasa"
