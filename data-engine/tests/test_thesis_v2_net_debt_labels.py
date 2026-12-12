"""A13 H-2: las dos «deuda neta» no pueden compartir rótulo.

Finanzas publica la cifra SIN arrendamientos. La tesis / kill switch usan
StartingPoint.net_debt, que solo suma arrendamientos bajo IFRS 16 (en
US GAAP van fuera, como en su EBITDA), y history_rows calcula la misma
definición según el flag ifrs16_leases_in_debt. El kill switch debe decir
la definición calculada y el ejercicio que mide; la tabla de comparables,
que cada comparable sigue su régimen; y el
payload de la tesis debe llevar si las inversiones a corto estaban declaradas
en ese cierre (si no, la cifra sin arrendamientos no las resta: no se suma 0
en silencio).
"""
from __future__ import annotations

from app.services.expert_team import thesis_v2 as T
from tests.test_thesis_v2 import _ctx

DEBT_LEASES = {
    "status": "OFICIAL",
    "date": "2026-01-25",
    "unit": "USD",
    "net_debt_ex_operating_leases": -2_140_000_000.0,
    "operating_lease_liabilities": 1_000_000_000.0,
    "net_debt_with_operating_leases": -1_140_000_000.0,
    "short_term_investments_included": False,
}


def _leverage_switch(ctx) -> dict:
    sw = {s["key"]: s for s in T.kill_switches(ctx.valuation, ctx.history)}
    return sw["apalancamiento"]


def test_kill_switch_apalancamiento_dice_con_arrendamientos_y_ejercicio() -> None:
    ctx = _ctx()  # historial 2021-2024; el último ejercicio es 2024
    ctx.valuation["citations"]["ifrs16_leases_in_debt"] = True
    lev = _leverage_switch(ctx)
    assert lev["metric"] == "Deuda neta (con arrendamientos) / EBITDA (ejercicio 2024)"


def test_kill_switch_us_gaap_dice_sin_arrendamientos() -> None:
    ctx = _ctx()
    ctx.valuation["citations"]["ifrs16_leases_in_debt"] = False
    lev = _leverage_switch(ctx)
    assert lev["metric"] == "Deuda neta (sin arrendamientos operativos) / EBITDA (ejercicio 2024)"
    assert lev["status"] in ("ok", "saltado")


def test_kill_switch_sin_historial_no_inventa_ejercicio() -> None:
    ctx = _ctx()
    sw = {s["key"]: s for s in T.kill_switches(ctx.valuation, [])}
    # Sin flag de régimen no se afirma definición; y sin año no se inventa fecha.
    assert sw["apalancamiento"]["metric"] == "Deuda neta / EBITDA"


def test_tabla_comparables_dice_segun_regimen() -> None:
    tabs = T.tables(_ctx())
    assert tabs["comparables"]["head"][4] == "Deuda neta / EBITDA (arrendamientos según régimen contable)"


def test_payload_tesis_lleva_si_hay_inversiones_corto_plazo_en_el_cierre() -> None:
    ctx = _ctx()
    ctx.debt_leases = dict(DEBT_LEASES)
    payload = T._payload_for_part(ctx, T.thesis_markers(ctx), T.tables(ctx), "a", {})
    deuda = payload["deuda_arrendamientos"]
    assert deuda["fecha"] == "2026-01-25"
    assert deuda["inversiones_corto_plazo_incluidas"] is False
    assert deuda["deuda_neta_sin_alquileres"] == "{{deuda.neta_sin_alquileres}}"
    assert deuda["deuda_neta_con_alquileres"] == "{{deuda.neta_con_alquileres}}"


def test_payload_tesis_con_inversiones_incluidas_lo_dice() -> None:
    ctx = _ctx()
    ctx.debt_leases = {**DEBT_LEASES, "short_term_investments_included": True}
    payload = T._payload_for_part(ctx, T.thesis_markers(ctx), T.tables(ctx), "a", {})
    assert payload["deuda_arrendamientos"]["inversiones_corto_plazo_incluidas"] is True
