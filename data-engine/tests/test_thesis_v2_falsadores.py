"""Falsadores de tesis: no presentar una métrica sin medir como un umbral satisfecho."""

import asyncio
import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from app.services.expert_team import thesis_v2 as T
from app.services.shareholder_irr_service import runway
from app.valuation import pre_revenue_irr
from tests.test_irr_tipo_empresa import _runway_val
from tests.test_thesis_v2 import _ctx
from tests.test_thesis_v2_guardia_cifras import _reply


def _company(cash=150, ocf=-140, capex=10):
    val = _runway_val()
    point = val["starting_point"]
    point.update(cash=cash, enterprise_value=1050 - cash, net_debt=50 - cash)

    def cite(metric, value):
        if value is None:
            return None
        return dict(metric=metric, value=value * 1e6, period="2025-12-31:FY", document="Informe anual 2025")

    val["citations"] = {
        "annual": {
            "operating_cash_flow": {"2025": cite("operating_cash_flow", ocf)},
            "capital_expenditure": {"2025": cite("capital_expenditure", capex)},
        },
        "cash_and_equivalents": cite("cash_and_equivalents", cash),
        "total_debt": cite("total_debt", 50),
    }
    hist = SimpleNamespace(operating_cash_flow=[ocf], capex=[capex], years=[2025])
    rw = runway(SimpleNamespace(**point), hist, val["citations"])
    val["runway"] = rw
    val["pre_revenue"] = {"runway": pre_revenue_irr.runway(cash, rw["free_cash_flow"], missing=rw["missing"])}
    return val


def _read(val):
    before = deepcopy(val)
    ctx = T.ThesisContext("TEST", "Test SA", val, [], [], T.kill_switches(val, []), None, [])
    received = {}

    async def provider(system, user, max_tokens, task):
        if task.endswith("_b"):
            received.update(json.loads(user))
        return await _reply("Margen de caja: {{caja.meses}}.")(system, user, max_tokens, task)

    res = asyncio.run(T.write_thesis(reasoner=provider, ctx=ctx))
    assert res.status == "ok" and val == before
    markers = T.thesis_markers(ctx)
    assert all(
        text == f"Margen de caja: {markers['caja.meses']}."
        for text in T.render(res.sections, markers).values()
    )
    rows = {r[0]: r[1] for r in T.tables(ctx)["escenarios"]["rows"]}
    assert received["kill_switches"] == ctx.switches
    return markers, rows, {s["key"]: s for s in received["kill_switches"]}


@pytest.mark.parametrize(
    ("inputs", "marker", "months", "quarters", "status"),
    [
        ({"cash": 0}, "0 meses", "0", "0,0", "saltado"),
        ({"cash": 75}, "6 meses", "6", "2,0", "saltado"),
        ({"cash": 149}, "< 12 meses", "< 12", "4,0", "saltado"),
        ({"cash": 150}, "12 meses", "12", "4,0", "ok"),
        ({"cash": 300}, "24 meses", "24", "8,0", "ok"),
        ({"ocf": 10}, "sin consumo", "sin consumo", "sin consumo", "No aplica"),
        ({"ocf": 20}, "sin consumo", "sin consumo", "sin consumo", "No aplica"),
        ({"ocf": -150, "capex": 0}, "12 meses", "12", "4,0", "ok"),
    ],
)
def test_mes_y_trimestre_con_el_mismo_estado(inputs, marker, months, quarters, status):
    markers, rows, switches = _read(_company(**inputs))
    assert markers["caja.meses"] == switches["runway"]["current"] == marker
    assert switches["runway"]["status"] == status
    assert rows["Meses de margen (runway)"] == months
    assert rows["Runway (trimestres)"] == quarters
    assert markers["caja.trimestres"] == (quarters if quarters == "sin consumo" else quarters + " trimestres")
    if status == "No aplica":
        assert switches["runway"]["action"] == "—"


@pytest.mark.parametrize(
    "gap", ["ocf", "capex", "missing_source", "wrong_year", "quarter", "cash", "cash_source"]
)
def test_sin_entrada_o_periodo_verificable_no_se_afirma_sin_consumo(gap):
    val = _company(**{gap: None} if gap in ("ocf", "capex") else {})
    if gap == "missing_source":
        val["runway"]["sources"]["ocf"].pop("document")
        val["runway"]["sources"]["ocf"]["source_type"] = "SEC"
    elif gap == "wrong_year":
        val["runway"]["sources"]["capex"]["period"] = "2024-12-31:FY"
    elif gap == "quarter":
        val["runway"]["sources"]["capex"]["period"] = "2025-12-31:Q4"
    elif gap == "cash":
        val["runway"]["cash"] = None
    elif gap == "cash_source":
        val["citations"].pop("cash_and_equivalents")
    markers, rows, switches = _read(val)
    assert markers["caja.meses"] == markers["caja.trimestres"] == "N/D"
    assert rows["Meses de margen (runway)"] == rows["Runway (trimestres)"] == "N/D"
    assert switches["runway"]["status"] == "No evaluable"
    assert switches["runway"]["action"] == "Aportar evidencia"
    if gap in ("ocf", "capex"):
        assert switches["runway"]["why"] == val["runway"]["missing"]


@pytest.mark.parametrize("old", [False, True])
def test_deuda_ausente_o_de_otro_cierre_invalida_ev_pero_no_el_consumo(old):
    val = _company(cash=800)
    if old:
        val["citations"]["total_debt"]["period"] = "2024-12-31:FY"
    else:
        val["runway"]["debt"] = None
    markers, rows, switches = _read(val)
    assert switches["runway"]["status"] == "ok"
    assert switches["ev_caja"]["status"] == "No evaluable"
    assert switches["ev_caja"]["action"] == "Aportar evidencia"
    assert switches["apalancamiento"]["status"] == "No evaluable"
    assert markers["caja.ev_caja"] == rows["Valor de empresa / caja"] == "N/D"


@pytest.mark.parametrize("years", [[2024], [2022, 2024]])
def test_sin_dos_ejercicios_consecutivos_no_se_da_por_cumplido(years):
    ctx = _ctx()
    for val in (ctx.valuation, _company()):
        switches = {s["key"]: s for s in T.kill_switches(val, [r for r in ctx.history if r["year"] in years])}
        assert switches["crecimiento"]["status"] == switches["dilucion"]["status"] == "No evaluable"
        assert switches["crecimiento"]["action"] == "Aportar evidencia"


def test_cierre_nominal_de_53_semanas_y_caja_posterior_son_validos():
    val = _company()
    for source in val["runway"]["sources"].values():
        source["period"] = "2026-01-03:FY"
    for key in ("cash_and_equivalents", "total_debt"):
        val["citations"][key]["period"] = "2026-03-31:Q1"
    assert _read(val)[2]["runway"]["status"] == "ok"


def test_sin_margen_ni_conversion_no_hay_visto_bueno():
    ctx = _ctx()
    ctx.history[-1].update(margin=None, conversion=None)
    switches = {s["key"]: s for s in T.kill_switches(ctx.valuation, ctx.history)}
    for key in ("margen", "conversion"):
        assert switches[key]["status"] == "No evaluable"
        assert switches[key]["action"] == "Aportar evidencia"


@pytest.mark.parametrize("cash", [0, -50])
def test_caja_cero_o_negativa_acreditada_ev_caja_no_aplica(cash):
    # EV/caja es indefinido con caja ≤ 0 (runway deja ev_to_cash=None):
    # con la evidencia completa no es «No evaluable / Aportar evidencia».
    switches = _read(_company(cash=cash))[2]
    assert switches["runway"]["status"] == "saltado"
    assert switches["ev_caja"]["status"] == "No aplica"
    assert switches["ev_caja"]["action"] == "—"


def test_caja_cero_sin_fuente_sigue_sin_evaluar():
    val = _company(cash=0)
    val["citations"].pop("cash_and_equivalents")
    switches = _read(val)[2]
    assert switches["ev_caja"]["status"] == "No evaluable"
    assert switches["ev_caja"]["action"] == "Aportar evidencia"


@pytest.mark.parametrize("old", [False, True])
def test_apalancamiento_con_escenarios_exige_deuda_del_mismo_cierre(old):
    # La rama con escenarios también comprueba same_balance: con la deuda
    # de otro cierre la fila queda «No evaluable», no se evalúa ni desaparece.
    val = _company(cash=800)
    val["scenarios"] = _ctx().valuation["scenarios"]
    val["starting_point"]["ebitda"] = 100.0
    if old:
        val["citations"]["total_debt"]["period"] = "2024-12-31:FY"
    switches = {s["key"]: s for s in T.kill_switches(val, _ctx().history)}
    assert switches["apalancamiento"]["status"] == ("No evaluable" if old else "ok")
    if old:
        assert switches["apalancamiento"]["action"] == "Aportar evidencia"


def test_apalancamiento_con_escenarios_sin_ebitda_positivo_no_desaparece():
    val = _company(cash=800)  # ebitda -150: el cociente no es comparable
    val["scenarios"] = _ctx().valuation["scenarios"]
    switches = {s["key"]: s for s in T.kill_switches(val, _ctx().history)}
    assert switches["apalancamiento"]["status"] == "No evaluable"
    assert switches["apalancamiento"]["action"] == "Aportar evidencia"
