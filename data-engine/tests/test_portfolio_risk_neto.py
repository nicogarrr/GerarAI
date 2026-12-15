"""Riesgo sobre el patrimonio NETO (auditoría 2026-12-15).

Con deuda de margen el peso bruto escondía el apalancamiento: la mayor
posición salía como 61,2 % de la cartera cuando era ~106 % del
patrimonio neto y la exposición bruta ~173 % del neto, sin escenarios
ni distancia a margin call. Aquí: ratios sobre neto, escenarios
−20 %/−40 %, caída que anula el neto y margen N/D declarado (sin
requisito de mantenimiento ni tipo del bróker no se inventa).
"""

from __future__ import annotations

import pytest

from app.valuation.portfolio_risk import calculate_portfolio_risk


def _pos(ticker, value, sector="Tech", factor_tags=None):
    return {
        "ticker": ticker,
        "market_value": value,
        "sector": sector,
        "factor_tags": factor_tags or [],
    }


def _apalancada():
    # Neto 1.000, bruto 1.730 (173 % del neto), ASTS 1.060
    # (61,3 % del bruto, 106 % del neto), deuda 730.
    positions = [_pos("ASTS", 1060.0, "Comunicaciones"), _pos("BN", 670.0, "Fin")]
    return calculate_portfolio_risk(positions, [{"currency": "EUR", "balance": -730.0}])


def test_exposicion_y_concentracion_sobre_neto():
    result = _apalancada()
    assert result["total_value"] == 1000.0
    assert result["weight_basis"] == "gross_equity"
    assert result["gross_exposure_pct_net"] == pytest.approx(1.73)
    assert result["debt_pct_net"] == pytest.approx(0.73)
    assert result["top_1_weight"] == pytest.approx(1060 / 1730)
    assert result["top_1_weight_net"] == pytest.approx(1.06)
    assert result["top_5_weight_net"] == pytest.approx(1.73)
    asts = next(row for row in result["positions"] if row["ticker"] == "ASTS")
    assert asts["weight"] == pytest.approx(1060 / 1730)
    assert asts["weight_net"] == pytest.approx(1.06)
    assert result["sector_exposure_net"]["Comunicaciones"] == pytest.approx(1.06)


def test_escenarios_menos_20_y_menos_40_sobre_neto():
    result = _apalancada()
    menos20, menos40 = result["scenarios"]
    assert menos20["shock_pct"] == -0.20
    assert menos20["delta_value"] == pytest.approx(-346.0)
    assert menos20["net_after"] == pytest.approx(654.0)
    # La deuda no cae: el neto cae un 34,6 %, no un 20 %.
    assert menos20["net_change_pct"] == pytest.approx(-0.346)
    assert menos40["net_after"] == pytest.approx(308.0)
    assert menos40["net_change_pct"] == pytest.approx(-0.692)
    # Tras caer, el apalancamiento relativo sube.
    assert menos40["gross_exposure_pct_net_after"] == pytest.approx(1730 * 0.6 / 308)


def test_caida_que_anula_el_neto_no_es_margin_call():
    result = _apalancada()
    assert result["wipeout_shock_pct"] == pytest.approx(-1000 / 1730)


def test_margen_nd_honesto_sin_datos_del_broker():
    margin = _apalancada()["margin"]
    assert margin["debt"] == 730.0
    assert margin["debt_pct_net"] == pytest.approx(0.73)
    assert margin["maintenance_requirement"] is None
    assert margin["distance_to_margin_call_pct"] is None
    assert margin["interest_rate_annual"] is None
    assert margin["annual_cost_estimate"] is None
    assert margin["unavailable_reason"] == "no_broker_maintenance_or_rate_data"


def test_alerta_concentracion_dice_el_peso_sobre_neto():
    mensajes = [a["message"] for a in _apalancada()["alerts"]]
    assert any(
        m.startswith("ASTS supera el 20 % de peso en la cartera")
        and "106,0 % de tu patrimonio neto" in m
        for m in mensajes
    )


def test_sin_deuda_los_ratios_sobre_neto_son_los_de_siempre():
    result = calculate_portfolio_risk(
        [_pos("AAA", 50.0)], [{"currency": "EUR", "balance": 50.0}]
    )
    assert result["gross_exposure_pct_net"] == pytest.approx(0.5)
    assert result["debt_pct_net"] == 0.0
    assert result["top_1_weight_net"] == pytest.approx(0.5)
    assert result["margin"]["debt"] == 0.0
    assert result["scenarios"][0]["net_change_pct"] == pytest.approx(-0.10)


def test_neto_no_positivo_ratios_null_nunca_porcentajes_absurdos():
    result = calculate_portfolio_risk(
        [_pos("AAA", 100.0)], [{"currency": "EUR", "balance": -150.0}]
    )
    assert result["total_value"] == -50.0
    assert result["gross_exposure_pct_net"] is None
    assert result["top_1_weight_net"] is None
    assert result["sector_exposure_net"] is None
    assert result["wipeout_shock_pct"] is None
    assert result["positions"][0]["weight_net"] is None
    assert all(s["net_change_pct"] is None for s in result["scenarios"])
    # La deuda sí es un dato real aunque el neto sea negativo.
    assert result["margin"]["debt"] == 150.0


def test_corto_gana_en_el_escenario_de_caida():
    result = calculate_portfolio_risk(
        [_pos("AAA", -50.0), _pos("BBB", 150.0)],
        [{"currency": "EUR", "balance": 0.0}],
    )
    # Valor firmado 100: caída del 20 % = −20 sobre el neto de 100.
    assert result["scenarios"][0]["delta_value"] == pytest.approx(-20.0)
    assert result["gross_exposure_pct_net"] == pytest.approx(2.0)


def test_caja_neta_positiva_no_borra_deuda_bruta_en_la_misma_divisa():
    result = calculate_portfolio_risk(
        [_pos("AAA", 100.0)],
        [{"currency": "EUR", "balance": 80.0}, {"currency": "EUR", "balance": -50.0}],
    )
    assert result["cash"] == {"EUR": 30.0}
    assert result["total_value"] == 130.0
    assert result["margin"]["debt"] == 50.0
    assert result["debt_pct_net"] == pytest.approx(50 / 130)
    assert result["weight_basis"] == "gross_equity"
    assert result["scenarios"][0]["net_after"] == pytest.approx(110.0)
    assert result["scenarios"][0]["debt_pct_net_after"] == pytest.approx(50 / 110)
    assert any("deuda" in item["message"] for item in result["alerts"])
