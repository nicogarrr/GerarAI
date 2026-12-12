"""Conciliacion en la vista previa: posiciones, caja de las patas y diferencias.

Auditoria A21 importadores: la vista previa solo contaba filas validas; no
decia que posicion ni que caja entraria, y la tolerancia de cuadre
(0,02 + 0,5 %) dejaba pasar en silencio diferencias de decenas de euros
entre el importe del extracto y cantidad x precio.
"""

from __future__ import annotations

import csv
import io

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models.entities import Base, Company, Position, Tenant, Transaction
from app.services.transaction_import_service import (
    ParsedTransaction,
    TransactionImportService,
)


@pytest.fixture(autouse=True)
def _no_redis(monkeypatch):
    monkeypatch.setattr("app.core.cache._redis_client", lambda: None)

TR_HEADER = (
    "datetime,date,account_type,category,type,asset_class,name,symbol,shares,price,amount,fee,tax,"
    "currency,original_amount,original_currency,fx_rate,description,transaction_id,counterparty_name,"
    "counterparty_iban,payment_reference,mcc_code"
)


def _tr_row(**kw) -> str:
    cols = TR_HEADER.split(",")
    base = dict.fromkeys(cols, "")
    base.update(kw)
    return ",".join(f'"{base[c]}"' for c in cols)


def test_trade_republic_reconciliation_and_mismatch_warning():
    rows = [
        _tr_row(date="2025-01-02", category="CASH", type="DEPOSIT", amount="10000",
                currency="EUR", transaction_id="d1"),
        _tr_row(date="2025-01-03", category="TRADING", type="BUY", asset_class="STOCK",
                name="Apple", symbol="US0378331005", shares="10", price="100",
                amount="-1001", fee="-1", currency="EUR", transaction_id="b1"),
        # Importe 40 EUR por encima de cantidad x precio, dentro de la
        # tolerancia del 0,5 %: antes entraba en silencio.
        _tr_row(date="2025-03-03", category="TRADING", type="BUY", asset_class="STOCK",
                name="World", symbol="IE00B4L5Y983", shares="100", price="100",
                amount="-10040", fee="0", currency="EUR", transaction_id="b2"),
    ]
    res = TransactionImportService().preview_import(
        ("\n".join([TR_HEADER, *rows]) + "\n").encode(), "tr.csv"
    )
    rec = res.reconciliation
    assert rec is not None and rec.legs == 2 and rec.rows_without_leg == 1
    assert rec.cash_is_statement_balance is False
    assert {(p.ticker, p.quantity_delta) for p in rec.positions} == {
        ("US0378331005", 10.0), ("IE00B4L5Y983", 100.0),
    }
    # Caja de las patas: -(10x100+1) - 100x100; el ingreso de 10000 no entra.
    assert [(c.currency, c.amount) for c in rec.cash] == [("EUR", -11001.0)]
    assert (rec.date_from, rec.date_to) == ("2025-01-03", "2025-03-03")
    assert any("difiere de cantidad x precio en 40.00 EUR" in w.message for w in res.warnings)


def test_degiro_reconciliation_splits_position_and_fee_cash_by_currency():
    header = ["Fecha", "Hora", "Producto", "ISIN", "Bolsa de", "Centro", "Numero", "Precio", "",
              "Valor local", "", "Valor", "", "Tipo de cambio", "Costes", "", "Total", "", "ID Orden"]
    rows = [
        ["03-01-2025", "10:00", "APPLE", "US0378331005", "NDQ", "X", "10", "100.00", "USD",
         "-1000.00", "USD", "-920.00", "EUR", "0.92", "-2.00", "EUR", "-922.00", "EUR", "o1"],
        ["04-02-2025", "10:00", "APPLE", "US0378331005", "NDQ", "X", "-4", "110.00", "USD",
         "440.00", "USD", "404.80", "EUR", "0.92", "-2.00", "EUR", "402.80", "EUR", "o2"],
    ]
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    res = TransactionImportService().preview_import(out.getvalue().encode(), "Transactions.csv")
    rec = res.reconciliation
    assert rec is not None and rec.legs == 4 and rec.rows_without_leg == 0
    assert [(p.ticker, p.currency, p.quantity_delta, p.legs) for p in rec.positions] == [
        ("US0378331005", "USD", 6.0, 2)
    ]
    # USD: -1000 + 440; EUR: comisiones -2 -2 (el total EUR del extracto,
    # -922/+402,80 con FX, no es la caja importada y la nota lo declara).
    assert {(c.currency, c.amount) for c in rec.cash} == {("USD", -560.0), ("EUR", -4.0)}
    assert not any("difiere" in w.message for w in res.warnings)


def test_generic_csv_also_reconciles():
    content = b"ticker,date,action,quantity,price,fees,currency\nAAA,2025-01-03,buy,10,100,1,EUR\n"
    res = TransactionImportService().preview_import(content, "generico.csv")
    rec = res.reconciliation
    assert rec is not None
    assert [(p.ticker, p.quantity_delta) for p in rec.positions] == [("AAA", 10.0)]
    assert [(c.currency, c.amount) for c in rec.cash] == [("EUR", -1001.0)]
