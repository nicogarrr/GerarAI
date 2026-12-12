"""IBKR Activity Statement CSV (secciones apiladas, solo Trades): ficheros SINTETICOS segun la documentacion de IBKR."""

from __future__ import annotations

import pytest

from app.services.broker_import import detect_broker_parser
from app.services.broker_import.ibkr_activity import _day, _num
from app.services.transaction_import_service import TransactionImportService

STMT = ["Statement,Header,Field Name,Field Value", "Statement,Data,BrokerName,Interactive Brokers"]
TRADES_HEAD = (
    "Trades,Header,DataDiscriminator,Asset Category,Currency,Symbol,Date/Time,Quantity,T. Price,C. Price,"
    "Proceeds,Comm/Fee,Basis,Realized P/L,MTM P/L,Code"
)
INFO = [
    "Financial Instrument Information,Header,Asset Category,Symbol,Description,Conid,Security ID,Listing Exch",
    "Financial Instrument Information,Data,Stocks,AAPL,APPLE INC,265598,US0378331005,NASDAQ",
    "Financial Instrument Information,Data,Stocks,NOID,NO ISIN CO,1,,NYSE",
]


def _t(
    kind="Order",
    cat="Stocks",
    ccy="USD",
    sym="AAPL",
    when='"2025-01-15, 09:30:00"',
    qty="10",
    price="150.25",
    proceeds="-1502.5",
    fee="-1",
):
    return f"Trades,Data,{kind},{cat},{ccy},{sym},{when},{qty},{price},152,{proceeds},{fee},1503.5,0,0,O"


def _csv(*lines, stmt=True, head=TRADES_HEAD, info=True, total=True) -> bytes:
    out = list(STMT if stmt else [])
    out.append(head)
    out += lines
    if total:
        out += [
            "Trades,SubTotal,,Stocks,USD,AAPL,,10,,,-1502.5,-1",
            "Trades,Total,,Stocks,USD,,,,,,-1502.5,-1",
        ]
    if info:
        out += INFO
    return ("\n".join(out) + "\n").encode()


def _prev(data: bytes, name="U1234567.csv"):
    return TransactionImportService().preview_import(data, name)


def _warn(res) -> str:
    return " | ".join(w.message for w in res.warnings)


def test_buy_sell_with_isin_fee_and_totals_ignored_detected_by_headers():
    res = _prev(
        _csv(_t(), _t(qty="-4", price="160", proceeds="640", fee="-0.5", when='"2025-02-03, 10:00:00"')),
        "x.txt",
    )
    assert res.success and res.detected_columns == {"broker": "ibkr_activity_statement"}
    assert (res.total_rows, res.valid_rows_count) == (2, 2) and not res.warnings
    a, b = res.preview_items
    assert (a.action, a.ticker, a.date, a.quantity, a.price, a.fees, a.currency) == (
        "buy",
        "US0378331005",
        "2025-01-15",
        10.0,
        150.25,
        1.0,
        "USD",
    )
    assert (b.action, b.date, b.quantity, b.fees) == ("sell", "2025-02-03", 4.0, 0.5)


def test_detection_requires_the_statement_header_and_does_not_hijack_other_csv():
    assert (
        detect_broker_parser(["Statement", "Header", "Field Name", "Field Value"]).name
        == "ibkr_activity_statement"
    )
    assert detect_broker_parser([" statement ", "HEADER", "field name", "FIELD VALUE", "extra"]) is not None
    assert detect_broker_parser(["Statement", "Header", "Field Name"]) is None
    assert detect_broker_parser(["Statement", "Data", "Field Name", "Field Value"]) is None
    assert detect_broker_parser(["ticker", "date", "quantity", "price"]) is None


def test_symbol_fallback_when_no_isin_and_warning():
    res = _prev(_csv(_t(sym="NOID"), _t(sym="AAPL")))
    assert [i.ticker for i in res.preview_items] == ["NOID", "US0378331005"]
    assert "1 operacion(es) usan el simbolo de IBKR como ticker" in _warn(res)


def test_no_instrument_section_uses_symbols_and_bad_symbol_is_warned():
    res = _prev(_csv(_t(), _t(sym="BRK B"), _t(sym=""), info=False))
    assert [i.ticker for i in res.preview_items] == ["AAPL"] and res.valid_rows_count == 1
    assert "forma no valida: anadela a mano (2 filas, la primera es la 5)" in _warn(res)


def test_order_rows_win_over_trade_rows_and_closedlot_is_warned():
    res = _prev(_csv(_t("Order"), _t("Trade"), _t("ClosedLot"), _t("ClosedLot")))
    assert res.valid_rows_count == 1 and res.total_rows == 4
    text = _warn(res)
    assert (
        "tipo Trade: se importa solo el nivel Order" in text
        and "tipo ClosedLot" in text
        and "(2 filas" in text
    )


def test_trade_rows_are_imported_when_there_are_no_order_rows():
    res = _prev(_csv(_t("Trade"), _t("ClosedLot")))
    assert res.valid_rows_count == 1 and "tipo ClosedLot: se importa solo el nivel Trade" in _warn(res)


def test_missing_or_blank_discriminator_is_warned_not_dropped():
    res = _prev(_csv(_t(kind="")))
    assert res.valid_rows_count == 0 and res.total_rows == 1 and "tipo vacio" in _warn(res)


def test_other_asset_categories_are_grouped_warnings():
    res = _prev(_csv(_t(), _t(cat="Forex", sym="EUR.USD"), _t(cat="Equity and Index Options"), _t(cat="")))
    assert res.valid_rows_count == 1
    text = _warn(res)
    assert (
        "categoria Forex no soportada" in text
        and "categoria Equity and Index Options" in text
        and "categoria vacia" in text
    )


def test_asset_category_stocks_is_case_insensitive():
    assert _prev(_csv(_t(cat="STOCKS"))).valid_rows_count == 1


def test_other_sections_are_counted_warnings_and_quiet_sections_are_not():
    extra = [
        "Dividends,Header,Currency,Date,Description,Amount",
        "Dividends,Data,USD,2025-03-01,AAPL Cash Dividend,10",
        "Dividends,Data,USD,2025-06-01,AAPL Cash Dividend,10",
        "Dividends,Total,,,,20",
        "Open Positions,Header,DataDiscriminator,Asset Category,Symbol,Quantity",
        "Open Positions,Data,Summary,Stocks,AAPL,10",
        "Account Information,Data,Name,Someone",
        "Codes,Data,O,Opening",
    ]
    res = _prev(("\n".join(_csv().decode().splitlines() + extra) + "\n").encode())
    text = _warn(res)
    # Dividendos ya entran como patas; Open Positions se contrasta (10 en
    # extracto y 0 importadas en este fixture sin trades: aviso).
    assert [(i.action, i.price) for i in res.preview_items] == [
        ("dividend", 10.0), ("dividend", 10.0)
    ]
    assert "Seccion Dividends" not in text and "Open Positions: US0378331005 figura con 10" in text
    assert "Account Information" not in text and "Codes" not in text and "Statement" not in text


def test_dividends_withholding_and_open_positions_mismatch():
    extra = [
        "Dividends,Header,Currency,Date,Description,Amount",
        'Dividends,Data,USD,2025-03-01,"AAPL(US0378331005) Cash Dividend USD 0.25 per Share",25',
        "Dividends,Data,USD,2025-03-02,AAPL Cash Dividend reversal,-25",
        "Withholding Tax,Header,Currency,Date,Description,Amount",
        "Withholding Tax,Data,USD,2025-03-01,AAPL Cash Dividend - US Tax,-3.75",
        "Withholding Tax,Data,USD,2025-03-05,Tax refund,3.75",
        "Interest,Header,Currency,Date,Description,Amount",
        "Interest,Data,USD,2025-03-31,USD Credit Interest,1.20",
        "Open Positions,Header,DataDiscriminator,Asset Category,Symbol,Quantity",
        "Open Positions,Data,Summary,Stocks,AAPL,20",
    ]
    res = _prev(("\n".join(_csv().decode().splitlines() + extra) + "\n").encode())
    cash = [(i.action, i.ticker, i.price, i.currency) for i in res.preview_items]
    assert cash == [
        ("dividend", "US0378331005", 25.0, "USD"),
        ("withholding", "US0378331005", 3.75, "USD"),
    ]
    text = _warn(res)
    # Reversion y devolucion fuera con aviso; interes contado como seccion.
    assert text.count("signo contrario") >= 1
    assert "Seccion Interest: 1 fila(s)" in text
    # Split/periodo parcial: 20 en extracto vs 0 importadas, declarado.
    assert "Open Positions: US0378331005 figura con 20" in text and "suman 0" in text


def test_columns_are_read_by_name_when_order_changes_and_header_can_repeat():
    head2 = (
        "Trades,Header,Currency,Symbol,DataDiscriminator,Asset Category,Quantity,T. Price,Date/Time,Proceeds"
    )
    row2 = 'Trades,Data,EUR,SAP,Order,Stocks,5,100,"2025-04-01, 09:00:00",-500'
    data = ("\n".join(STMT + [TRADES_HEAD, _t(), head2, row2]) + "\n").encode()
    res = _prev(data)
    assert res.valid_rows_count == 2
    assert res.preview_items[1].ticker == "SAP" and res.preview_items[1].fees == 0.0


def test_data_row_before_any_header_or_without_required_columns_is_an_error():
    res = _prev(("\n".join(STMT + [_t()]) + "\n").encode())
    assert res.valid_rows_count == 0 and res.total_rows == 1 and [e.field for e in res.errors] == ["header"]
    res = _prev(_csv(_t(), head="Trades,Header,DataDiscriminator,Asset Category,Currency,Symbol,Quantity"))
    assert res.valid_rows_count == 0 and [e.field for e in res.errors] == ["header"]


def test_proceeds_contrast_with_literal_tolerance_and_sign():
    # 10 x 100 = 1000 -> tolerancia 5,02
    def one(proceeds, qty="10"):
        return _prev(_csv(_t(qty=qty, price="100", proceeds=proceeds, fee="0")))

    assert one("-1005.02").valid_rows_count == 1 and one("-994.98").valid_rows_count == 1
    for bad in ("-1005.03", "-994.97", "-5000", "-11000", "-1"):
        res = one(bad)
        assert res.valid_rows_count == 0 and "Proceeds no cuadra con cantidad x precio" in _warn(res), bad
    for qty, proceeds in (("10", "1000"), ("-10", "-1000")):
        res = one(proceeds, qty)
        assert res.valid_rows_count == 0 and "signo del importe (Proceeds) incoherente" in _warn(res)
    assert one("1000", "-10").valid_rows_count == 1


def test_fee_is_not_used_to_pass_the_contrast():
    res = _prev(_csv(_t(qty="10", price="100", proceeds="-1100", fee="-100")))
    assert res.valid_rows_count == 0 and "no cuadra" in _warn(res)


def test_thousands_separators_and_missing_fee_column_value():
    res = _prev(_csv(_t(qty='"1,000"', price="2.5", proceeds='"-2,500"', fee="")))
    assert (
        res.valid_rows_count == 1
        and res.preview_items[0].quantity == 1000.0
        and res.preview_items[0].fees == 0.0
    )


def test_invalid_rows_are_errors_and_do_not_block_valid_ones():
    res = _prev(
        _csv(
            _t(),
            _t(when="mañana"),
            _t(ccy="EURO"),
            _t(qty="abc"),
            _t(price=""),
            _t(proceeds="x"),
            _t(fee="x"),
            _t(qty="0", proceeds="0"),
            _t(price="0", proceeds="0"),
            _t(qty="0.0000001", proceeds="-0.00001"),
            _t(qty="1" + "0" * 21, price="1", proceeds="-1"),
            _t(qty="1", price="1" + "0" * 21, proceeds="-1"),
            _t(fee="-" + "9" * 21),
            _t(qty="nan"),
        )
    )
    assert res.valid_rows_count == 1 and not res.success
    by_row = {e.row_number: (e.field, e.message) for e in res.errors}
    assert len(by_row) == 13
    assert by_row[len(STMT) + 2 + 1] == ("date", "Fecha ausente o no valida")
    assert {f for f, _ in by_row.values()} == {"date", "currency", "quantity"}
    assert sum(m == "Cantidad o precio fuera de rango" for _, m in by_row.values()) == 6


def test_helpers_numbers_and_dates():
    from decimal import Decimal

    assert _num("1,234.5") == Decimal("1234.5") and _num("-2") == Decimal(-2)
    assert _num("") is None and _num("abc") is None and _num("nan") is None and _num("inf") is None
    assert _day("2025-01-15, 09:30:00") == "2025-01-15" and _day("20250115;093000") == "2025-01-15"
    assert _day("20250115") == "2025-01-15" and _day("2025-02-30") is None and _day("202501150") is None
    assert _day("x") is None and _day("") is None


def test_custom_mapping_bypasses_detection():
    res = TransactionImportService().preview_import(
        _csv(_t()), "x.csv", custom_mapping={"ticker": "Statement"}
    )
    assert "broker" not in res.detected_columns


@pytest.mark.parametrize("sep_line", ["", "   "])
def test_blank_lines_are_ignored(sep_line):
    raw = _csv(_t(), _t(qty="-1", proceeds="150.25")).decode().replace("\n", f"\n{sep_line}\n")
    assert _prev(raw.encode()).valid_rows_count == 2


def test_instrument_section_edge_cases_do_not_break_or_invent_isins():
    lines = [
        "Financial Instrument Information,Data,Stocks,AAPL,APPLE,1,US0378331005,NASDAQ",  # antes de la cabecera
        "Financial Instrument Information,Header,Asset Category,Symbol,Security ID",
        "Financial Instrument Information,Total,,,",
        "Financial Instrument Information,Data,Stocks,AAPL",  # fila corta
        "Financial Instrument Information,Data,Stocks,,US0378331005",  # sin simbolo
        "Financial Instrument Information,Data,Stocks,AAPL,not-an-isin",
        "Financial Instrument Information,Data,Stocks,AAPL,us0378331005",
        "Financial Instrument Information,Data,Stocks,AAPL,US5949181045",  # repetido: gana el primero valido
        "X",
    ]
    res = _prev(("\n".join(STMT + [TRADES_HEAD, _t()] + lines) + "\n").encode())
    assert res.preview_items[0].ticker == "US0378331005"
    no_symbol = [
        "Financial Instrument Information,Header,Asset Category,Description",
        "Financial Instrument Information,Data,Stocks,APPLE",
    ]
    res = _prev(("\n".join(STMT + [TRADES_HEAD, _t()] + no_symbol) + "\n").encode())
    assert res.preview_items[0].ticker == "AAPL"


def test_subtotal_rows_do_not_decide_the_level():
    res = _prev(_csv(_t("Trade", sym="NOID"), "Trades,SubTotal,Order,Stocks,USD,NOID,,10,,,-1,-1"))
    assert res.valid_rows_count == 1 and res.preview_items[0].ticker == "NOID"


def test_one_cell_instrument_row_does_not_crash():
    res = _prev(("\n".join(STMT + [TRADES_HEAD, _t(), "Financial Instrument Information"]) + "\n").encode())
    assert res.valid_rows_count == 1
