"""Propiedad (bd83c7c3a): TR nunca importa una fila con importe/comision ilegibles.

El bug: una celda de ``amount`` o ``fee`` presente pero no numerica caia por
la via del ausente: el importe se saltaba en silencio y, peor, la comision se
importaba como CERO fabricado (fee=None -> fee_abs=0 -> el contraste cuadraba
y la operacion entraba sin comision). El fix las convierte en error de fila.

Propiedades sobre filas por lo demas importables (TRADING/BUY/STOCK):

1. ``amount`` ilegible -> error de la fila con field="amount" y CERO items.
2. ``fee`` ilegible -> error de la fila con field="fee" y CERO items (nunca
   una operacion importada con la comision fabricada a cero).
3. Fuzz de cortesia: celdas arbitrarias nunca hacen saltar al parser.

Mutante que la rompe: retirar los dos bloques `... is None and get(...)` del
fix; 1 sigue sin importar pero ya NO hay error (salta el assert del error) y
2 importa la operacion con comision cero (salta el assert de items).
"""
from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from app.services.broker_import.common import number_or_none
from app.services.broker_import.trade_republic import TradeRepublicParser

_HEADERS = [
    "transaction_id", "date", "category", "type", "asset_class", "symbol",
    "counterparty_name", "shares", "price", "amount", "fee", "tax", "currency",
]


def _row(amount: str = "1000", fee: str = "1") -> list[str]:
    return [
        "tx-1", "2026-01-05", "TRADING", "BUY", "STOCK", "AAPL",
        "Broker", "10", "100", amount, fee, "0", "EUR",
    ]


def _illegible(field: str):
    """Celdas no vacias que number_or_none no convierte en numero, con cualquier marca."""
    return (
        st.text(min_size=1, max_size=12)
        .map(str.strip)
        .filter(lambda s: s != "")
        .filter(lambda s: number_or_none(s, None) is None and number_or_none(s, ",") is None)
    )


@given(bad_amount=_illegible("amount"))
def test_illegible_amount_is_row_error_and_never_imports(bad_amount):
    result = TradeRepublicParser().parse(_HEADERS, [_row(amount=bad_amount)])
    assert result.preview_items == []
    assert any(e.row_number == 2 and e.field == "amount" for e in result.errors), result.errors


@given(bad_fee=_illegible("fee"))
def test_illegible_fee_is_row_error_and_never_imports_with_zero_fee(bad_fee):
    result = TradeRepublicParser().parse(_HEADERS, [_row(fee=bad_fee)])
    assert result.preview_items == [], "comision ilegible importada (fabricada a cero)"
    assert any(e.row_number == 2 and e.field == "fee" for e in result.errors), result.errors


@given(cells=st.lists(st.text(max_size=12), min_size=len(_HEADERS), max_size=len(_HEADERS)))
def test_parser_never_raises_on_arbitrary_cells(cells):
    TradeRepublicParser().parse(_HEADERS, [cells])
