"""Coste derivado del ledger cuando la conciliación IBKR enmascara el extracto.

7 de 7 posiciones en revisión salían con coste y G/P N/D pese a tener
operaciones reales: la estimación etiquetada sale de esas operaciones
(coste medio), nunca del extracto con unidad sin verificar.
"""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.services.ibkr_cost_reconciliation import (
    derived_cost_from_trades,
    mask_cost_under_review,
)


def _trade(action, quantity, price, *, day=1, currency="USD", fees="0", tid=1):
    return SimpleNamespace(
        action=action, quantity=Decimal(quantity), price=Decimal(price),
        fees=Decimal(fees), currency=currency, trade_date=date(2026, 1, day), id=tid,
    )


def test_derived_average_cost_with_partial_sell():
    trades = [
        _trade("buy", "10", "100", day=1, tid=1),
        _trade("buy", "10", "120", day=2, tid=2),
        _trade("sell", "5", "150", day=3, tid=3),
    ]
    derived = derived_cost_from_trades(trades, "USD")
    # Coste medio 110; quedan 15 acciones con coste 1650.
    assert derived["average_cost"] == 110.0
    assert derived["cost_basis_native"] == 1650.0
    assert derived["basis"] == "trades_ledger"
    assert derived["trades_quantity"] == 15.0


def test_derived_cost_refuses_mixed_currency_split_and_empty():
    assert derived_cost_from_trades([_trade("buy", "1", "10", currency="EUR")], "USD") is None
    assert derived_cost_from_trades(
        [_trade("buy", "1", "10"), _trade("split", "4", "0", day=2, tid=2)], "USD") is None
    assert derived_cost_from_trades([], "USD") is None
    assert derived_cost_from_trades(
        [_trade("buy", "5", "10"), _trade("sell", "5", "12", day=2, tid=2)], "USD") is None


def test_mask_exposes_derived_pnl_labelled_and_masks_verified_fields():
    payload = {
        "quantity": 15.0, "market_price": 130.0, "average_cost": 999.0,
        "cost_basis": 1.0, "cost_basis_native": 1.0, "cost_basis_base": 1.0,
        "unrealized_pnl": 1.0, "unrealized_pnl_native": 1.0,
        "unrealized_pnl_base": 1.0, "pnl_price_effect_base": 1.0,
        "pnl_fx_effect_base": 1.0,
    }
    review = {
        "status": "not_comparable", "reason": "sales_or_adjustments",
        "cost_derived": {
            "average_cost": 110.0, "cost_basis_native": 1650.0,
            "currency": "USD", "basis": "trades_ledger", "trades_quantity": 15.0,
        },
    }
    out = mask_cost_under_review(payload, review, include_unverified=True)
    # Lo verificado sigue enmascarado; la estimación va etiquetada aparte.
    assert out["average_cost"] is None
    assert out["unrealized_pnl_base"] is None
    assert out["cost_unverified"]["basis"] == "trades_ledger"
    assert out["cost_unverified"]["average_cost"] == 110.0
    assert out["cost_unverified"]["cost_basis_native"] == 1650.0
    assert out["cost_unverified"]["unrealized_pnl_native"] == 300.0


def test_mask_without_derived_or_verified_unit_exposes_nothing():
    payload = {"quantity": 5.0, "market_price": 130.0, "average_cost": 100.0,
               "cost_basis_native": 500.0, "unrealized_pnl_native": 150.0}
    review = {"status": "not_comparable", "reason": "no_native_trades"}
    out = mask_cost_under_review(payload, review, include_unverified=True)
    assert "cost_unverified" not in out
    assert out["average_cost"] is None
