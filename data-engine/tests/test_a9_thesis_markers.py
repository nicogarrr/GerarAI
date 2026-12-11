"""Marcadores canónicos en la tesis (auditorías 9/10/11, H5, 0.7 punto 2).

Una sola cifra oficial por métrica: PER, BPA, ROIC, dividendo (por acción,
rentabilidad y payout, todos con el mismo BPA) y método del crecimiento
implícito. Todos salen del punto de partida y del historial con fuente,
nunca del texto del modelo; sin dato, N/D con ejercicio o motivo.
"""

import pytest

from app.services.expert_team import thesis_v2 as T
from app.services.shareholder_irr_service import run_valuation
from app.valuation import shareholder_irr as E
from app.valuation import shareholder_irr_rules as R


def _ctx(*, net_income=900.0, dividends=130.0, roic=0.12, price=60.0):
    sp = E.StartingPoint(
        price=price, shares_diluted=180.0, revenue=6400.0, ebitda=1450.0,
        net_income=net_income, debt=3000.0, currency="EUR",
    )
    hist = R.History(
        years=[2021, 2022, 2023, 2024],
        revenue=[5000.0, 5600.0, 6000.0, 6400.0],
        earnings=[1100.0, 1250.0, 1300.0, 1450.0],
        operating_cash_flow=[900.0, 1000.0, 1050.0, 1200.0],
        capex=[-300.0, -320.0, -330.0, -350.0],
        dividends=[-100.0, -110.0, -120.0, -130.0],
        buybacks=[0.0, -200.0, -100.0, -150.0],
        acquisitions=[-200.0, -250.0, -150.0, -300.0],
    )
    val = run_valuation(sp, hist, peer_multiples=[12.0, 14.0, 16.0], discount_rate=0.09)
    val.update({
        "status": "ok", "as_of": "2026-11-08", "fingerprint": "f" * 64, "warnings": [],
        "peers": [],
        "method": {"chosen": "tir_ev_ebitda", "discarded": {}},
        "citations": {"annual": {}, "price": {"document": "Cierre"}},
    })
    rows = [
        {
            "year": y, "revenue": r, "growth": None, "margin": e / r,
            "conversion": 0.5, "shares": 180.0, "fcf": 600.0, "fcf_per_share": 3.3,
            "ebitda": e, "net_income": net_income, "dividends": dividends,
            "buybacks": None, "acquisitions": None, "roic": roic,
            "roic_missing": [] if roic is not None else ["patrimonio", "deuda", "caja"],
        }
        for y, r, e in zip(hist.years, hist.revenue, hist.earnings, strict=True)
    ]
    sw = T.kill_switches(val, rows)
    return T.ThesisContext("TEST", "Test SA", val, rows, [], sw, 0.03, [], {})


def test_per_bpa_roic_dividendo_con_mismo_bpa():
    m = T.thesis_markers(_ctx())
    # BPA 900 / 180 = 5,00 €; PER 60 / 5 = 12,0x; dividendo 130 / 180 =
    # 0,72 € por acción; rentabilidad 0,72 / 60 = 1,2 %; payout 130/900.
    assert m["punto.bpa"] == "5,00 €"
    assert m["punto.per"] == "12,0x"
    assert m["punto.per_ejercicio"] == "2024"
    assert m["punto.roic"] == "12,0 %"
    assert m["punto.roic_ejercicio"] == "2024"
    assert m["punto.dividendo_accion"] == "0,72 €"
    assert m["punto.rentabilidad_dividendo"] == "1,2 %"
    assert m["punto.payout_dividendo"] == "14,4 %"
    assert m["punto.dividendo_ejercicio"] == "2024"


def test_crecimiento_implicito_declara_su_metodo():
    m = T.thesis_markers(_ctx())
    assert m["descuenta.crecimiento"] == "3,0 %"
    assert "TIR base a 10 años = coste del capital" in m["descuenta.metodo"]


def test_sin_beneficio_per_y_dividendo_son_nd():
    m = T.thesis_markers(_ctx(net_income=None, dividends=130.0))
    assert m["punto.bpa"] == "N/D"
    assert m["punto.per"] == "N/D"
    assert m["punto.per_ejercicio"] == "N/D"
    # El dividendo por acción no depende del BPA; el payout sí.
    assert m["punto.dividendo_accion"] == "0,72 €"
    assert m["punto.payout_dividendo"] == "N/D"


def test_sin_roic_motivo_con_piezas_que_faltan():
    m = T.thesis_markers(_ctx(roic=None))
    assert m["punto.roic"] == "N/D"
    assert m["punto.roic_ejercicio"] == "N/D"
    assert m["punto.roic_motivo"] == "Falta: patrimonio, deuda, caja"


def test_sin_dividendo_todo_dividendo_nd():
    m = T.thesis_markers(_ctx(dividends=None))
    assert m["punto.dividendo_accion"] == "N/D"
    assert m["punto.rentabilidad_dividendo"] == "N/D"
    assert m["punto.payout_dividendo"] == "N/D"
    assert m["punto.dividendo_ejercicio"] == "N/D"


def test_bpa_negativo_no_da_per():
    m = T.thesis_markers(_ctx(net_income=-100.0))
    assert m["punto.bpa"] == "−0,56 €"
    assert m["punto.per"] == "N/D"
