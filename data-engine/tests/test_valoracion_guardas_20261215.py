"""Guardas de valoración (auditoría 2026-12-15): TIR, DCF, comparables,
dilución y ROIC.

Cada test fija un caso que antes devolvía una cifra inventada o N/D
silencioso en vez del resultado correcto o de la negativa explícita.
"""

from __future__ import annotations

import math

import pytest

from app.services.expert_team.thesis_v2 import history_rows
from app.valuation.dcf_fcff import (
    ConvergenceDCFInputs,
    DCFInputs,
    TerminalFCFNotPositiveError,
    run_dcf,
    run_dcf_margin_convergence,
)
from app.valuation.dilution_model import DilutionInput, run_dilution
from app.valuation.relative_multiples import (
    RelativeMultipleError,
    derive_multiple,
    implied_value,
)
from app.valuation.shareholder_irr import irr


# --- TIR -----------------------------------------------------------------

def test_irr_sin_flujos_es_none_no_menos_99():
    assert irr([]) is None
    assert irr([-100.0]) is None
    assert irr([-100.0, math.nan]) is None


def test_irr_por_encima_del_300_porciento_no_es_none():
    # 100x en 2 años: TIR = sqrt(100) - 1 = 900 %. Con el bracket fijo
    # [-99 %, 300 %] devolvía None y weighted() anulaba el escenario.
    assert irr([-1.0, 0.0, 100.0]) == pytest.approx(9.0, abs=1e-6)
    # Caso normal intacto: -100, +110 en un año = 10 %.
    assert irr([-100.0, 110.0]) == pytest.approx(0.10, abs=1e-9)


# --- DCF -----------------------------------------------------------------

def _dcf(**overrides) -> DCFInputs:
    base = dict(
        revenue=1000.0, revenue_growth=0.05, fcf_margin=0.15, wacc=0.09,
        terminal_growth=0.02, net_debt=100.0, shares_outstanding=50.0,
    )
    base.update(overrides)
    return DCFInputs(**base)


def test_dcf_ingresos_negativos_con_margen_negativo_no_inventa_fcf():
    # (-1000) * (-15 %) = FCF positivo: antes valoraba la empresa.
    with pytest.raises(TerminalFCFNotPositiveError):
        run_dcf(_dcf(revenue=-1000.0, fcf_margin=-0.15))


def test_dcf_nan_y_crecimiento_menor_que_menos_100_lanzan():
    with pytest.raises(ValueError, match="finite"):
        run_dcf(_dcf(revenue=math.nan))
    with pytest.raises(ValueError, match="finite"):
        run_dcf(_dcf(wacc=math.inf))
    with pytest.raises(ValueError, match="revenue_growth"):
        run_dcf(_dcf(revenue_growth=-1.5))


def test_dcf_convergencia_mismas_guardas():
    with pytest.raises(ValueError, match="finite"):
        run_dcf_margin_convergence(ConvergenceDCFInputs(
            revenue=1000.0, revenue_growth=0.1, initial_fcf_margin=-0.1,
            target_fcf_margin=math.nan, wacc=0.1, terminal_growth=0.02,
            net_debt=0.0, shares_outstanding=10.0,
        ))


def test_dcf_caso_normal_y_minoritarios_negativos_siguen_valiendo():
    assert run_dcf(_dcf()).value_per_share > 0
    # Déficit atribuible a minoritarios: saldo real, suma al equity.
    con_deficit = run_dcf(_dcf(minority_interest=-50.0)).value_per_share
    assert con_deficit > run_dcf(_dcf()).value_per_share


# --- Comparables -----------------------------------------------------------

def test_comparable_ev_negativo_es_nd_no_multiplo_negativo():
    # Capitalización 100, caja neta 500: EV = -400 sobre EBITDA 50.
    reading = derive_multiple(
        "ev_to_ebitda", price=10.0, shares=10.0,
        fundamentals={"ebitda": 50.0}, net_debt=-500.0,
    )
    assert reading.status == "not_meaningful"
    assert reading.value is None


def test_implied_value_denominador_no_positivo_todos_los_tipos():
    # P/B con patrimonio negativo y EV/Sales con ingresos negativos
    # devolvían precio implícito negativo; derive_multiple ya era N/D.
    with pytest.raises(RelativeMultipleError):
        implied_value(kind="pb", peer_multiple=2.0,
                      fundamentals={"book_value": -100.0},
                      price=10.0, shares=10.0)
    with pytest.raises(RelativeMultipleError):
        implied_value(kind="ev_to_sales", peer_multiple=3.0,
                      fundamentals={"revenue": -100.0},
                      price=10.0, shares=10.0, net_debt=0.0)
    with pytest.raises(RelativeMultipleError):
        implied_value(kind="pe", peer_multiple=0.0,
                      fundamentals={"eps": 2.0}, price=10.0, shares=10.0)
    # Caso normal intacto.
    assert implied_value(kind="pe", peer_multiple=15.0,
                         fundamentals={"eps": 2.0},
                         price=10.0, shares=10.0) == pytest.approx(30.0)


# --- Dilución --------------------------------------------------------------

def _dilution(**overrides) -> DilutionInput:
    base = dict(current_shares=100.0, new_capital_needed=50.0,
                issuance_price=5.0, current_value_per_share=8.0)
    base.update(overrides)
    return DilutionInput(**base)


def test_dilucion_nan_inf_lanzan_y_prima_sin_valor_positivo_es_none():
    with pytest.raises(ValueError, match="finite"):
        run_dilution(_dilution(new_capital_needed=math.inf))
    with pytest.raises(ValueError, match="finite"):
        run_dilution(_dilution(current_shares=math.nan))
    # Emitir a 5 sobre un valor de -3: prima -1,67 se leía como descuento.
    negativo = run_dilution(_dilution(current_value_per_share=-3.0))
    assert negativo["issuance_premium_to_value"] is None
    assert negativo["diluted_value_per_share"] == pytest.approx(-250.0 / 110.0)


# --- ROIC ------------------------------------------------------------------

def test_roic_tesis_no_promedia_con_un_ejercicio_de_hace_cinco_anos():
    cites = {"annual": {
        "revenue": {"2020": {"value": 1_000_000_000},
                    "2025": {"value": 1_000_000_000}},
        "operating_income": {"2020": {"value": 200_000_000},
                             "2025": {"value": 220_000_000}},
    }}
    points = {
        "total_equity": {2020: 500.0, 2025: 550.0},
        "total_debt": {2020: 300.0, 2025: 400.0},
        "cash_and_equivalents": {2020: 100.0, 2025: 150.0},
    }
    rows = history_rows(cites, "pe", points)
    # 2025 sin 2024: capital de cierre 800, no la media (700+800)/2.
    assert rows[1]["roic"] == pytest.approx(165.0 / 800.0)
    # Y el crecimiento 2020->2025 no es anual: N/D.
    assert rows[1]["growth"] is None
