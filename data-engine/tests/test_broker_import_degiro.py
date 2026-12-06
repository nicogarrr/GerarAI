"""Importador de DEGIRO (Transacciones 19 columnas y Estado de cuenta 12): fixtures sinteticas."""

from __future__ import annotations

import csv
import io
from decimal import Decimal

from app.services.broker_import import detect_broker_parser
from app.services.transaction_import_service import TransactionImportService

TX_HEADER = [
    "Fecha",
    "Hora",
    "Producto",
    "ISIN",
    "Bolsa de",
    "Centro de ejecución",
    "Número",
    "Precio",
    "",
    "Valor local",
    "",
    "Valor",
    "",
    "Tipo de cambio",
    "Costes de transacción",
    "",
    "Total",
    "",
    "ID Orden",
]
ACC_HEADER = [
    "Fecha",
    "Hora",
    "Fecha valor",
    "Producto",
    "ISIN",
    "Descripción",
    "Tipo",
    "Variación",
    "",
    "Saldo",
    "",
    "ID Orden",
]
ISIN_A, ISIN_B = "ES0105336038", "US0378331005"


def _csv(header, rows, delimiter=",") -> bytes:
    out = io.StringIO()
    w = csv.writer(out, delimiter=delimiter, quoting=csv.QUOTE_MINIMAL, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    return out.getvalue().encode("utf-8")


def _tx(
    date="24-11-2021",
    isin=ISIN_A,
    qty="1",
    price="8.8450",
    pccy="EUR",
    fee="",
    fccy="",
    tccy="EUR",
    oid="o-1",
    fx="",
    local=None,
):
    if local is None:
        try:
            value = -abs(Decimal(qty.replace(",", ".") or "0")) * Decimal(price.replace(",", ".") or "0")
            local = f"{value:.4f}"
        except Exception:  # noqa: BLE001 - fila de prueba con numeros rotos a proposito
            local = "0"
        if "," in price + qty:
            local = local.replace(".", ",")
    return [
        date,
        "14:02",
        "BBVA ETF",
        isin,
        "MAD",
        "XMAD",
        qty,
        price,
        pccy,
        local,
        pccy,
        local,
        pccy,
        fx,
        fee,
        fccy,
        local,
        tccy,
        oid,
    ]


def _acc(desc, amount, date="15-03-2022", isin=ISIN_B, ccy="USD"):
    return [date, "09:00", date, "APPLE INC", isin, desc, "", ccy, amount, "EUR", "100,00", ""]


def _preview(header, rows, **kw):
    return TransactionImportService().preview_import(_csv(header, rows, **kw), "cualquier.csv")


def _warn(res) -> str:
    return " | ".join(w.message for w in res.warnings)


def test_detection_is_structural_and_multilanguage():
    assert detect_broker_parser(TX_HEADER).name == "degiro_transactions"
    en = [
        "Date",
        "Time",
        "Product",
        "ISIN",
        "Reference exchange",
        "Venue",
        "Quantity",
        "Price",
        "",
        "Local value",
        "",
        "Value",
        "",
        "Exchange rate",
        "Transaction costs",
        "",
        "Total",
        "",
        "Order ID",
    ]
    assert detect_broker_parser(en).name == "degiro_transactions"
    nl = list(en)
    nl[2] = "Product"
    de = list(en)
    de[2] = "Produkt"
    assert detect_broker_parser(de).name == "degiro_transactions"
    assert detect_broker_parser(ACC_HEADER).name == "degiro_account"
    assert (
        detect_broker_parser(
            [
                "Date",
                "Time",
                "Value date",
                "Product",
                "ISIN",
                "Description",
                "FX",
                "Change",
                "",
                "Balance",
                "",
                "Order Id",
            ]
        ).name
        == "degiro_account"
    )
    # Sin ISIN en su sitio, o sin producto delante, o con otro numero de columnas: no es DEGIRO.
    assert detect_broker_parser(TX_HEADER[:3] + ["Codigo"] + TX_HEADER[4:]) is None
    assert detect_broker_parser(TX_HEADER[:2] + ["Nombre"] + TX_HEADER[3:]) is None
    assert detect_broker_parser(TX_HEADER[:-1]) is None
    assert detect_broker_parser(ACC_HEADER[:4] + ["Codigo"] + ACC_HEADER[5:]) is None
    assert detect_broker_parser(ACC_HEADER[:3] + ["Nombre"] + ACC_HEADER[4:]) is None
    assert detect_broker_parser(ACC_HEADER + ["extra"]) is None


def test_transactions_buy_and_sell_by_sign_of_number():
    res = _preview(
        TX_HEADER, [_tx(qty="3", price="10.5"), _tx(date="01-02-2022", qty="-2", price="12", oid="o-2")]
    )
    assert res.success and res.detected_columns == {"broker": "degiro_transactions"}
    buy, sell = res.preview_items
    assert (buy.ticker, buy.date, buy.action, buy.quantity, buy.price, buy.fees, buy.currency) == (
        ISIN_A,
        "2021-11-24",
        "buy",
        3.0,
        10.5,
        0.0,
        "EUR",
    )
    assert (sell.action, sell.quantity, sell.date, sell.row_number) == ("sell", 2.0, "2022-02-01", 3)


def test_transactions_fee_in_same_currency_goes_in_the_row():
    res = _preview(TX_HEADER, [_tx(fee="-2.00", fccy="EUR")])
    assert res.valid_rows_count == 1 and res.preview_items[0].fees == 2.0


def test_transactions_fee_in_other_currency_becomes_a_fee_row_not_a_conversion():
    res = _preview(TX_HEADER, [_tx(pccy="USD", fee="-1.50", fccy="EUR", tccy="EUR", fx="1.13", isin=ISIN_B)])
    buy, fee = res.preview_items
    assert (buy.currency, buy.fees) == ("USD", 0.0)
    assert (fee.action, fee.quantity, fee.price, fee.currency, fee.ticker, fee.date) == (
        "fee",
        1.0,
        1.5,
        "EUR",
        ISIN_B,
        "2021-11-24",
    )


def test_transactions_fee_currency_falls_back_to_total_currency_or_warns():
    fallback = _preview(TX_HEADER, [_tx(pccy="USD", fee="-1.5", fccy="", tccy="EUR", isin=ISIN_B)])
    assert fallback.preview_items[1].currency == "EUR"
    same = _preview(TX_HEADER, [_tx(fee="-1.5", fccy="", tccy="EUR")])
    assert same.preview_items[0].fees == 1.5 and len(same.preview_items) == 1
    none = _preview(TX_HEADER, [_tx(fee="-1.5", fccy="", tccy="")])
    assert none.preview_items[0].fees == 0.0 and "Costes sin divisa" in _warn(none)
    bad = _preview(TX_HEADER, [_tx(fee="-1.5", fccy="EURO", tccy="")])
    assert bad.preview_items[0].fees == 0.0 and "Costes sin divisa" in _warn(bad)


def test_transactions_multiple_executions_of_one_order_are_all_kept():
    res = _preview(TX_HEADER, [_tx(qty="3", oid="same"), _tx(qty="4", oid="same")])
    assert res.valid_rows_count == 2 and not res.warnings


def test_transactions_identical_row_is_dropped_with_warning():
    res = _preview(TX_HEADER, [_tx(), _tx(), _tx(qty="2")])
    assert res.valid_rows_count == 2
    assert "identica a la fila 2" in _warn(res) and res.warnings[0].row_number == 3


def test_transactions_price_zero_rows_are_warned_not_invented():
    res = _preview(TX_HEADER, [_tx(price="0", qty="5", oid=""), _tx(price="0.0000", qty="6", oid="")])
    assert res.valid_rows_count == 0 and res.success
    assert "2 filas" in _warn(res) and "no se inventa el coste" in _warn(res)


def test_transactions_invalid_rows_are_errors_and_do_not_block_valid_ones():
    res = _preview(
        TX_HEADER,
        [
            _tx(),
            _tx(isin="NOPE", oid="a"),
            _tx(isin="", oid="b"),
            _tx(date="31-02-2022", oid="c"),
            _tx(qty="", oid="d"),
            _tx(qty="0", oid="e"),
            _tx(price="x", oid="f"),
            _tx(price="-3", oid="g"),
            _tx(pccy="EURO", oid="h"),
            _tx(qty="1e30", oid="i"),
            _tx(fee="-1e30", fccy="EUR", oid="j"),
            _tx(qty="0.0000001", oid="k"),
        ],
    )
    assert res.valid_rows_count == 1 and not res.success
    assert {e.row_number: e.field for e in res.errors} == {
        3: "isin",
        4: "isin",
        5: "date",
        6: "quantity",
        7: "quantity",
        8: "quantity",
        9: "quantity",
        10: "currency",
        11: "quantity",
        12: "fees",
        13: "quantity",
    }


def test_transactions_decimal_comma_variant_and_ambiguous_thousands():
    comma = _preview(TX_HEADER, [_tx(qty="2,5", price="10,25", fee="-1,5", fccy="EUR")])
    assert (comma.preview_items[0].quantity, comma.preview_items[0].price, comma.preview_items[0].fees) == (
        2.5,
        10.25,
        1.5,
    )
    amb = _preview(TX_HEADER, [_tx(qty="3,450", price="10,25")])
    assert amb.preview_items[0].quantity == 3.45
    semi = _preview(TX_HEADER, [_tx(qty="2,5", price="10,25")], delimiter=";")
    assert semi.preview_items[0].price == 10.25


def test_transactions_short_row_does_not_crash():
    res = _preview(TX_HEADER, [["24-11-2021", "14:02", "X", ISIN_A]])
    assert res.valid_rows_count == 0 and not res.success


def test_account_imports_dividends_and_withholding_only():
    res = _preview(
        ACC_HEADER,
        [
            _acc("Dividendo", "12,50"),
            _acc("Impuesto sobre dividendo", "-1,88"),
            _acc("Dividend", "3.40", date="16-03-2022"),
            _acc("Dividend Tax", "-0.51", date="16-03-2022"),
        ],
    )
    assert res.success and res.detected_columns == {"broker": "degiro_account"}
    kinds = [(i.action, i.price, i.currency, i.date, i.ticker) for i in res.preview_items]
    assert kinds == [
        ("dividend", 12.5, "USD", "2022-03-15", ISIN_B),
        ("withholding", 1.88, "USD", "2022-03-15", ISIN_B),
        ("dividend", 3.4, "USD", "2022-03-16", ISIN_B),
        ("withholding", 0.51, "USD", "2022-03-16", ISIN_B),
    ]
    assert all(i.quantity == 1.0 and i.fees == 0.0 for i in res.preview_items)


def test_account_other_languages_for_dividend_and_tax():
    res = _preview(
        ACC_HEADER,
        [
            _acc("Dividende", "5,00"),
            _acc("Dividendbelasting", "-0,75"),
            _acc("Dividendensteuer", "-0,50"),
            _acc("Impôt sur dividende", "-0,10"),
        ],
    )
    assert [i.action for i in res.preview_items] == ["dividend", "withholding", "withholding", "withholding"]


def test_account_trades_are_warned_to_avoid_duplicating_transactions():
    res = _preview(
        ACC_HEADER,
        [
            _acc("Compra 10 APPLE INC@105,20 USD (US0378331005)", "-1052,00"),
            _acc("Buy 5 APPLE INC@180,25 USD (US0378331005)", "-901,25"),
            _acc("Venta 1 X@10 EUR (US0378331005)", "10,00", ccy="EUR"),
        ],
    )
    assert res.valid_rows_count == 0 and res.success
    assert "informe Transacciones" in _warn(res) and "3 filas" in _warn(res)


def test_account_noise_and_unknown_descriptions_are_aggregated_warnings():
    res = _preview(
        ACC_HEADER,
        [
            _acc("Ingreso", "100,00", ccy="EUR"),
            _acc("flatex Withdrawal", "-50,00", ccy="EUR"),
            _acc("Comisión de conectividad con el mercado", "-2,50", ccy="EUR"),
            _acc("Algo raro nuevo", "1,00", ccy="EUR"),
        ],
    )
    assert res.valid_rows_count == 0 and res.success
    text = _warn(res)
    assert "movimiento de efectivo o comision" in text and "descripcion no reconocida" in text
    assert len(res.warnings) == 2 and "3 filas" in res.warnings[0].message


def test_account_stock_dividends_and_refunds_and_reversals_are_warned():
    res = _preview(
        ACC_HEADER,
        [
            _acc("Dividendo en acciones", "5,00"),
            _acc("Stock Dividend", "5,00", isin="US0378331005"),
            _acc("Impuesto sobre dividendo", "0,90"),
            _acc("Dividendo", "-4,00"),
            _acc("Dividendo", "0,00"),
        ],
    )
    assert res.valid_rows_count == 0 and res.success
    text = _warn(res)
    for needle in (
        "dividendo en acciones",
        "devolucion de retencion",
        "dividendo negativo",
        "dividendo sin importe",
    ):
        assert needle in text


def test_account_invalid_rows_are_errors():
    res = _preview(
        ACC_HEADER,
        [
            _acc("Dividendo", "1,00"),
            _acc("Dividendo", "1,00", isin="BAD"),
            _acc("Dividendo", "1,00", date="99-99-2022"),
            _acc("Dividendo", "x"),
            _acc("Dividendo", "1e30"),
            _acc("Dividendo", "1,00", ccy="EURO"),
        ],
    )
    assert res.valid_rows_count == 1 and not res.success
    assert {e.row_number: e.field for e in res.errors} == {
        3: "isin",
        4: "date",
        5: "amount",
        6: "amount",
        7: "currency",
    }


def test_account_short_row_does_not_crash():
    res = _preview(ACC_HEADER, [["15-03-2022", "09:00", "15-03-2022", "X", ISIN_B, "Dividendo"]])
    assert res.valid_rows_count == 0 and res.warnings


def test_account_amount_with_thousands_and_comma_decimal():
    res = _preview(ACC_HEADER, [_acc("Dividendo", "1.234,56"), _acc("Dividendo", "3,450", date="16-03-2022")])
    assert [i.price for i in res.preview_items] == [1234.56, 3.45]


def test_transactions_fee_range_and_unreadable_fee_are_errors():
    big = _preview(TX_HEADER, [_tx(fee="-1000000000000000000000", fccy="EUR")])
    assert big.errors[0].field == "fees" and "fuera de rango" in big.errors[0].message
    junk = _preview(TX_HEADER, [_tx(fee="abc", fccy="EUR")])
    assert (
        junk.errors[0].field == "fees"
        and "no numericos" in junk.errors[0].message
        and junk.valid_rows_count == 0
    )


def test_transactions_local_value_must_match_number_times_price():
    # numero x precio = 100; tolerancia 0,02 + 0,5% = 0,52 (limites literales)
    ok = _preview(
        TX_HEADER,
        [_tx(qty="1", price="100", local="-100.52"), _tx(qty="1", price="100", local="-99.48", oid="b")],
    )
    assert ok.valid_rows_count == 2
    for bad, oid in (("-100.53", "c"), ("-99.47", "d"), ("", "e"), ("abc", "f"), ("-500", "g")):
        res = _preview(TX_HEADER, [_tx(qty="1", price="100", local=bad, oid=oid)])
        assert res.valid_rows_count == 0 and res.success and not res.errors
        assert "no se importa un coste sin contrastar" in _warn(res)
    # venta: valor local positivo
    sell = _preview(TX_HEADER, [_tx(qty="-2", price="50", local="100")])
    assert sell.preview_items[0].action == "sell"


def test_transactions_rows_equal_except_order_id_are_not_merged():
    # Dos ejecuciones iguales de ordenes distintas (o de una orden en dos fills): ambas cuentan.
    res = _preview(TX_HEADER, [_tx(qty="3", oid="order-A"), _tx(qty="3", oid="order-B")])
    assert res.valid_rows_count == 2 and not res.warnings
    assert [i.row_number for i in res.preview_items] == [2, 3]
