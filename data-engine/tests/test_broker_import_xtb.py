"""Importador XTB (xlsx, hoja de operaciones de efectivo): libros SINTETICOS construidos desde los campos del convertidor abierto."""

from __future__ import annotations

import datetime as dt
import io

import openpyxl
import pytest

from app.services.broker_import.xtb import _account_currency, _day, _number, _ticker, parse_xtb_sheet
from app.services.transaction_import_service import TransactionImportService

HEAD = ["ID", "Type", "Time", "Symbol", "Comment", "Amount"]
META = [["Account", "123456", "Currency", "EUR"], [], ["Cash Operations"]]


def _book(rows, meta=None, head=HEAD, extra_sheets=True, name="CASH OPERATION HISTORY") -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "OPEN POSITION"
    if extra_sheets:
        ws.append(["Position", "Symbol", "Volume"])
        ws.append([1, "X.US", 2])
    cash = wb.create_sheet(name) if extra_sheets else ws
    if not extra_sheets:
        ws.title = name
    for r in META if meta is None else meta:
        cash.append(r)
    cash.append(head)
    for r in rows:
        cash.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _t(i, kind, symbol, comment, amount, when="26.03.2025 11:47:01"):
    return [i, kind, when, symbol, comment, amount]


def _prev(data: bytes, name="report.xlsx"):
    return TransactionImportService().preview_import(data, name)


def _warn(res) -> str:
    return " | ".join(w.message for w in res.warnings)


BUY = _t(1, "Stock purchase", "SAN.ES", "OPEN BUY 10/10 @ 4.50", -45.0)


def test_buy_sell_detected_by_headers_not_filename_with_account_currency():
    res = _prev(
        _book([BUY, _t(2, "Stock sale", "SAN.ES", "CLOSE BUY 4 @ 5.00", 20.0, "27/03/2025 10:00:00")]),
        "cualquier-cosa.xlsx",
    )
    assert (
        res.success
        and res.detected_columns == {"broker": "xtb_cash_operations"}
        and res.valid_rows_count == 2
    )
    a, b = res.preview_items
    assert (a.action, a.ticker, a.date, a.quantity, a.price, a.currency) == (
        "buy",
        "SAN.MC",
        "2025-03-26",
        10.0,
        4.5,
        "EUR",
    )
    assert (b.action, b.date, b.quantity, b.price) == ("sell", "2025-03-27", 4.0, 5.0)
    assert not res.warnings


def test_columns_are_read_by_name_when_order_changes():
    head = ["ID", "Type", "Time", "Comment", "Symbol", "Amount"]
    row = [1, "Stock purchase", "26.03.2025 11:47:01", "OPEN BUY 10 @ 4.50", "SAN.ES", -45.0]
    res = _prev(_book([row], head=head))
    assert res.valid_rows_count == 1 and res.preview_items[0].ticker == "SAN.MC"


def test_works_when_cash_sheet_is_the_only_or_not_first_sheet():
    assert _prev(_book([BUY], extra_sheets=False)).valid_rows_count == 1
    assert _prev(_book([BUY], extra_sheets=True)).valid_rows_count == 1


def test_non_xtb_workbook_falls_through_to_generic_importer():
    wb = openpyxl.Workbook()
    wb.active.append(["ticker", "date", "quantity", "price"])
    wb.active.append(["AAPL", "2025-01-02", 1, 100])
    out = io.BytesIO()
    wb.save(out)
    res = _prev(out.getvalue())
    assert res.detected_columns.get("ticker") and res.valid_rows_count == 1
    assert "broker" not in res.detected_columns


def test_corrupt_xlsx_keeps_generic_error_and_custom_mapping_bypasses():
    with pytest.raises(ValueError):
        _prev(b"PK\x03\x04garbage")
    res = TransactionImportService().preview_import(
        _book([BUY]), "x.xlsx", custom_mapping={"ticker": "Symbol"}
    )
    assert "broker" not in res.detected_columns


def test_dividend_and_withholding_use_account_currency_amount():
    res = _prev(
        _book(
            [
                _t(1, "DIVIDENT", "FB.US", "FB.US USD 0.5250/ SHR", 10.5),
                _t(2, "Withholding Tax", "FB.US", "FB.US USD WHT 15%", -1.58),
                _t(3, "Dividend", "FB.US", "FB.US USD 0.5250/ SHR", -1.0),
                _t(4, "Withholding Tax", "FB.US", "WHT 15% refund", 1.0),
            ]
        )
    )
    assert [(i.action, i.ticker, i.quantity, i.price, i.currency) for i in res.preview_items] == [
        ("dividend", "FB", 1.0, 10.5, "EUR"),
        ("withholding", "FB", 1.0, 1.58, "EUR"),
    ]
    text = _warn(res)
    assert "dividendo negativo" in text and "devolucion de retencion" in text


def test_wht_by_comment_prefix_with_generic_type():
    res = _prev(_book([_t(1, "Tax", "FB.US", "WHT 15%", -1.0)]))
    assert res.preview_items[0].action == "withholding"


def test_other_types_are_grouped_warnings_not_silent():
    res = _prev(
        _book(
            [
                _t(1, "Deposit", "", "Transfer in", 1000),
                _t(2, "Deposit", "", "Transfer in", 500),
                _t(3, "Free funds interests", "", "Interest", 0.4),
                _t(4, "Spin-off", "X.US", "spin", 0),
                _t(5, "", "", "", 0),
                [6, None, None, None, None, None],
            ]
        )
    )
    assert res.valid_rows_count == 0 and res.success and res.total_rows == 6
    text = _warn(res)
    assert (
        "operacion de efectivo (Deposit), no es una operacion de cartera (2 filas, la primera es la" in text
    )
    assert "(Free funds interests)" in text and "(Spin-off)" in text and "(sin tipo)" in text


def test_duplicate_id_is_dropped_with_warning_and_missing_id_is_not_deduped():
    res = _prev(
        _book(
            [
                BUY,
                _t(1, "Stock purchase", "SAN.ES", "OPEN BUY 10 @ 4.50", -45.0),
                _t("", "Stock purchase", "SAN.ES", "OPEN BUY 10 @ 4.50", -45.0),
                _t("", "Stock purchase", "SAN.ES", "OPEN BUY 10 @ 4.50", -45.0),
            ]
        )
    )
    assert res.valid_rows_count == 3
    dup = [w for w in res.warnings if w.field == "id"]
    assert len(dup) == 1 and "mismo ID que la fila" in dup[0].message


def test_contrast_with_literal_tolerance_and_sign():
    # 10 x 10 = 100 -> tolerancia 0,52
    def one(amount, kind="Stock purchase"):
        return _prev(_book([_t(1, kind, "SAN.ES", "OPEN BUY 10 @ 10.00", amount)]))

    assert one(-100.52).valid_rows_count == 1 and one(-99.48).valid_rows_count == 1
    for bad in (-100.53, -99.47, -500):
        res = one(bad)
        assert res.valid_rows_count == 0 and "no cuadra con cantidad x precio" in _warn(res)
    res = one(100.0)
    assert res.valid_rows_count == 0 and "signo del importe contrario" in _warn(res)
    res = one(-100.0, "Stock sale")
    assert res.valid_rows_count == 0 and "signo del importe contrario" in _warn(res)
    assert one(100.0, "Stock sale").valid_rows_count == 1


def test_foreign_currency_trade_imports_at_derived_account_currency_price():
    # AAPL.US (USD) con cuenta EUR: el importe EUR es el coste contrastado;
    # entra con precio derivado y el FX implicito declarado, no se pierde la
    # posicion (era el hueco grande del piloto XTB).
    res = _prev(_book([_t(1, "Stock purchase", "AAPL.US", "OPEN BUY 10 @ 200.00", -1850.0)]))
    assert res.success and res.valid_rows_count == 1
    item = res.preview_items[0]
    assert (item.ticker, item.quantity, item.price, item.currency) == ("AAPL", 10.0, 185.0, "EUR")
    assert item.notes and "200.00 USD" in item.notes and "0.925000" in item.notes
    assert "precio derivado del importe" in _warn(res)
    rec = res.reconciliation
    assert rec is not None
    assert [(p.ticker, p.quantity_delta) for p in rec.positions] == [("AAPL", 10.0)]
    assert [(c.currency, c.amount) for c in rec.cash] == [("EUR", -1850.0)]


def test_foreign_currency_trade_with_implausible_ratio_is_warned_not_imported():
    # Ratio 0,005: no es un FX EUR/USD, es un dato roto.
    res = _prev(_book([_t(1, "Stock purchase", "AAPL.US", "OPEN BUY 1 @ 200.00", -1.0)]))
    assert res.valid_rows_count == 0 and res.success and "no se importa un coste sin contrastar" in _warn(res)


def test_comment_without_quantity_price_and_partial_fill_notation():
    res = _prev(
        _book(
            [
                _t(1, "Stock purchase", "SAN.ES", "algo raro", -45.0),
                _t(2, "Stocks/ETF purchase", "SAN.ES", "CLOSE SELL 2/10 @ 5.00", -10.0),
            ]
        )
    )
    assert res.valid_rows_count == 1 and res.preview_items[0].quantity == 2.0
    assert "sin cantidad y precio reconocibles" in _warn(res)


def test_symbol_suffix_mapping_and_unknown_suffix():
    pairs = {
        "A.US": "A",
        "B.UK": "B.L",
        "C.DE": "C.DE",
        "D.ES": "D.MC",
        "E.FR": "E.PA",
        "F.NL": "F.AS",
        "G.IT": "G.MI",
        "H.PL": "H.WA",
        "i.es": "I.MC",
    }
    assert {k: _ticker(k) for k in pairs} == pairs
    assert (
        _ticker("X.ZZ") is None
        and _ticker("PLAIN") is None
        and _ticker("") is None
        and _ticker(".ES") is None
    )
    res = _prev(
        _book(
            [
                _t(1, "Stock purchase", "X.ZZ", "OPEN BUY 1 @ 10", -10.0),
                _t(2, "Stock purchase", "", "OPEN BUY 1 @ 10", -10.0),
            ]
        )
    )
    assert res.valid_rows_count == 0 and "anadela a mano (2 filas, la primera es la" in _warn(res)


def test_missing_account_currency_imports_nothing_and_says_so():
    res = _prev(_book([BUY], meta=[["Account", "123"]]))
    assert res.valid_rows_count == 0 and "moneda de la cuenta" in _warn(res)


def test_account_currency_label_variants():
    assert _account_currency([["Currency:", None, "usd"]]) == "USD"
    assert _account_currency([["x", "Divisa", "EUR"]]) == "EUR"
    assert _account_currency([["Moneda", "EUR"]]) == "EUR"
    assert _account_currency([["Currency", "euros"]]) is None
    assert _account_currency([["Currency"]]) is None and _account_currency([]) is None


def test_invalid_rows_are_errors_and_do_not_block_valid_ones():
    res = _prev(
        _book(
            [
                BUY,
                _t(2, "Stock purchase", "SAN.ES", "OPEN BUY 10 @ 4.50", -45.0, "no-fecha"),
                _t(3, "Stock purchase", "SAN.ES", "OPEN BUY 10 @ 4.50", "abc"),
                _t(4, "Stock purchase", "SAN.ES", "OPEN BUY 10 @ 4.50", 0),
                _t(5, "Stock purchase", "SAN.ES", "OPEN BUY 10 @ 4.50", None),
                _t(6, "Stock purchase", "SAN.ES", "OPEN BUY 10 @ 4.50", 1e30),
                _t(7, "Stock purchase", "SAN.ES", "OPEN BUY 0.0000001 @ 4.50", -1),
                _t(8, "Stock purchase", "SAN.ES", "OPEN BUY 10 @ 0", -1),
                _t(9, "Stock purchase", "SAN.ES", "OPEN BUY 1e30 @ 4.50", -1),
            ]
        )
    )
    assert res.valid_rows_count == 1 and not res.success
    fields = {e.row_number: e.field for e in res.errors}
    assert fields[len(META) + 3] == "date" and "amount" in fields.values() and "quantity" in fields.values()
    assert sorted(set(fields.values())) == ["amount", "date", "quantity"]


def test_huge_quantity_and_price_literals():
    big = "9" * 21
    res = _prev(
        _book(
            [
                _t(1, "Stock purchase", "SAN.ES", f"OPEN BUY 1 @ {big}", -1.0),
                _t(2, "Stock purchase", "SAN.ES", f"OPEN BUY {big} @ 1", -1.0),
            ]
        )
    )
    assert [e.message for e in res.errors] == ["Titulos o precio fuera de rango"] * 2


def test_row_limit(monkeypatch):
    import app.services.broker_import.xtb as xtb

    monkeypatch.setattr(xtb, "MAX_IMPORT_ROWS", 2)
    rows = [HEAD] + [_t(i, "Deposit", "", "", 1) for i in range(3)]
    with pytest.raises(ValueError, match="maximo de 2 filas"):
        parse_xtb_sheet(rows)
    assert parse_xtb_sheet(rows[:3]) is not None


def test_header_must_be_complete_and_within_first_rows():
    assert parse_xtb_sheet([["ID", "Type", "Time", "Symbol", "Amount"]]) is None
    assert parse_xtb_sheet([[]] * 40 + [HEAD]) is None
    assert parse_xtb_sheet([[]] * 39 + [HEAD]) is not None


def test_date_parsing_variants():
    assert (
        _day(dt.datetime(2025, 3, 26, 11, 47)) == "2025-03-26" and _day(dt.date(2025, 3, 26)) == "2025-03-26"
    )
    assert _day("26.03.2025 11:47:01") == "2025-03-26" and _day("26/03/2025 11:47:01") == "2025-03-26"
    assert (
        _day("5.3.2025") == "2025-03-05"
        and _day("2025-03-26 11:47:01") == "2025-03-26"
        and _day("2025-03-26") == "2025-03-26"
    )
    assert (
        _day("31.02.2025") is None and _day("2025-02-30") is None and _day("x") is None and _day(None) is None
    )


def test_number_parsing_variants():
    from decimal import Decimal

    assert _number(-45.5) == Decimal("-45.5") and _number(3) == Decimal(3) and _number(True) is None
    assert _number("1,234.56") == Decimal("1234.56") and _number("1.234,56") == Decimal("1234.56")
    assert (
        _number("-4,5") == Decimal("-4.5")
        and _number("4.5") == Decimal("4.5")
        and _number(" 4 5 ") == Decimal(45)
    )
    assert _number("") is None and _number(None) is None and _number("abc") is None


def test_valid_zip_that_is_not_a_workbook_falls_to_generic_error():
    import zipfile

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("a.txt", "hola")
    with pytest.raises(ValueError, match="Error al leer el archivo Excel"):
        _prev(out.getvalue())


def test_currency_label_with_empty_value_is_not_a_currency():
    assert _account_currency([["Currency", None, ""]]) is None


def test_spanish_type_words_and_spin_off_dividend_is_not_a_dividend():
    res = _prev(
        _book(
            [
                _t(1, "Acciones compra", "SAN.ES", "OPEN BUY 10 @ 4.50", -45.0),
                _t(2, "Acciones venta", "SAN.ES", "CLOSE BUY 10 @ 4.50", 45.0),
                _t(3, "Acciones vende", "SAN.ES", "CLOSE BUY 10 @ 4.50", 45.0),
                _t(4, "Spin-off dividend", "SAN.ES", "spin", 5.0),
            ]
        )
    )
    assert [i.action for i in res.preview_items] == ["buy", "sell", "sell"]
    assert "(Spin-off dividend)" in _warn(res)


def test_exact_error_per_row_for_zero_huge_and_tiny_values():
    def err(row):
        r = _prev(_book([row]))
        assert r.valid_rows_count == 0 and len(r.errors) == 1 and not r.warnings
        return r.errors[0]

    assert err(_t(1, "Dividend", "FB.US", "d", 0)).message == "Importe ausente, cero o no numerico"
    assert (
        err(_t(1, "Stock purchase", "SAN.ES", "OPEN BUY 10 @ 4.50", 1e30)).message == "Importe fuera de rango"
    )
    assert (
        err(_t(1, "Stock purchase", "SAN.ES", "OPEN BUY 0.0000001 @ 4.50", -1)).message
        == "Titulos o precio fuera de rango"
    )
    assert (
        err(_t(1, "Stock purchase", "SAN.ES", "OPEN BUY 10 @ 0", -1)).message
        == "Titulos o precio fuera de rango"
    )
    assert err(_t(1, "Stock purchase", "SAN.ES", "OPEN BUY 10 @ 4.50", "abc")).field == "amount"


def test_second_matching_sheet_is_warned_not_silent():
    wb = openpyxl.Workbook()
    for title, symbol in (("A", "SAN.ES"), ("B", "BBVA.ES"), ("C", "ITX.ES")):
        ws = wb.active if title == "A" else wb.create_sheet(title)
        ws.title = title
        for r in META + [HEAD, _t(1, "Stock purchase", symbol, "OPEN BUY 10 @ 4.50", -45.0)]:
            ws.append(r)
    out = io.BytesIO()
    wb.save(out)
    res = _prev(out.getvalue())
    assert [i.ticker for i in res.preview_items] == ["SAN.MC"]
    assert "2 hoja(s) mas parecen operaciones de efectivo de XTB: solo se importa la primera" in _warn(res)
    one = _prev(_book([BUY]))
    assert not one.warnings


def test_fee_argument_of_cost_contrast_is_zero():
    # 10 x 10 = 100: ni 100 +/- 1000 ni 1100/-900 pueden pasar el contraste
    for amount in (-1100, -1099, -900, -1000, -99.4, -100.6):
        res = _prev(_book([_t(1, "Stock purchase", "SAN.ES", "OPEN BUY 10 @ 10.00", amount)]))
        assert res.valid_rows_count == 0 and "no cuadra con cantidad x precio" in _warn(res), amount


def test_exactly_two_matching_sheets_warn_about_one_ignored():
    wb = openpyxl.Workbook()
    for title in ("A", "B"):
        ws = wb.active if title == "A" else wb.create_sheet(title)
        ws.title = title
        for r in META + [HEAD, BUY]:
            ws.append(r)
    out = io.BytesIO()
    wb.save(out)
    assert "1 hoja(s) mas parecen" in _warn(_prev(out.getvalue()))
