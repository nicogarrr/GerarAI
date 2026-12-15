"""Hueco precio ↔ valor justo: margen (V-P)/V frente a potencial (V-P)/P.

Auditoría 15-dic-2026: NVDA +66,3 % en el screener frente a +196,8 %
en recomendaciones (mismo V/P, dos fórmulas sin declarar); AAPL
−67,5 % frente a −74 % (entradas distintas: no reconcilian); UBER
+167 % en Inicio frente a +158,7 % en recomendaciones (mismo
potencial, precio en vivo frente a precio de sesión).
"""

import pytest

from app.valuation.margin_convention import (
    MARGIN_OF_SAFETY_CONVENTION,
    UPSIDE_CONVENTION,
    fair_value_gap_consistent,
    margin_of_safety_from_upside,
    upside_from_margin_of_safety,
)


def test_conventions_are_distinct_and_declared():
    assert MARGIN_OF_SAFETY_CONVENTION == "discount_to_value_v1"
    assert UPSIDE_CONVENTION == "upside_from_price_v1"
    assert MARGIN_OF_SAFETY_CONVENTION != UPSIDE_CONVENTION


def test_nvda_margin_and_upside_are_the_same_ratio():
    assert upside_from_margin_of_safety(0.663) == pytest.approx(1.968, abs=0.01)
    assert margin_of_safety_from_upside(1.968) == pytest.approx(0.663, abs=0.001)
    assert fair_value_gap_consistent(0.663, 1.968)


def test_aapl_margin_and_upside_do_not_reconcile():
    # V/P implícito 0,60 frente a 0,26: valor justo o precio distintos
    # (orientativo en el screener frente a publicable aquí). Discrepancia
    # declarada, nunca una cifra única ni un promedio.
    assert not fair_value_gap_consistent(-0.675, -0.74)
    assert margin_of_safety_from_upside(-0.74) < -1


def test_uber_same_upside_live_vs_session_price_is_within_tolerance():
    margin_home = margin_of_safety_from_upside(1.67)
    assert margin_home == pytest.approx(0.625, abs=0.001)
    assert fair_value_gap_consistent(margin_home, 1.587)


def test_unreadable_figures_convert_to_none_not_a_number():
    assert upside_from_margin_of_safety(None) is None
    assert upside_from_margin_of_safety(1.0) is None
    assert upside_from_margin_of_safety(float("nan")) is None
    assert margin_of_safety_from_upside(None) is None
    assert margin_of_safety_from_upside(-1.0) is None
    assert not fair_value_gap_consistent(None, 0.5)
