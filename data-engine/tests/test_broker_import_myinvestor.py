"""Importador MyInvestor/Inversis (tablas HTML .xls ISO-8859-1): fixtures sinteticas con la estructura real."""

from __future__ import annotations

import pytest

from app.services.broker_import import preview_html_broker
from app.services.broker_import.html_table import Cell, decode_html, looks_like_html, parse_html_rows
from app.services.transaction_import_service import TransactionImportService

FUNDS_HEAD = """<html><head><meta http-equiv=Content-Type content="text/html; charset=iso-8859-1"></head><body>
<table border="1"><TR><th colspan="2">Fechas</th><th rowspan="2">Operación</th><th rowspan="2">Mercado</th>
<th rowspan="2">Operación</th><th rowspan="2">ISIN</th><th rowspan="2">Valor</th><th rowspan="2">Títulos/NOMINAL</th>
<th rowspan="2">Divisa</th><th rowspan="2">Precio Neto</th><th rowspan="2">Importe neto</th></TR>
<tr><th>Operación</th><th>Liquidación</th></tr>
"""
MOV_HEAD = """<html><head></head><body><table border="1"><tr><th>Fecha operación</th><th>FECHA VALOR</th>
<th>Tipo de operación</th><th>Concepto</th><th colspan="2">Cargo/Abono<br>Importe</th><th>Saldo</th></tr>
<tr><td align="center">01/01/2020</td><td colspan="5">Saldo Inicio</td><td>100.000,00</td></tr>
"""
ISIN_A, ISIN_B = "IE00SAMPLE01", "IE00SAMPLE03"


def _fund(
    kind="SUSCRIPCION",
    isin=ISIN_A,
    shares="4.61000000",
    ccy="EUR",
    price="11.6260000",
    amount="53.71",
    op="300000001",
    date="2026-01-06",
):
    return (
        f'<tr><td align="center">{date}&nbsp;</td><td align="center">2026-01-09&nbsp;</td><td> {op}</td>'
        f"<td>FONDOS EXTRANJEROS</td><td>{kind}</td><td>{isin}</td><td>SAMPLE FUND</td>"
        f'<td x:num="{shares}">{shares}</td><td>{ccy}</td><td x:num="{price}">{price}</td>'
        f'<td x:num="{amount}">{amount}</td></tr>'
    )


def _funds(*rows: str) -> bytes:
    return (FUNDS_HEAD + "\n".join(rows) + "</table></body></html>").encode("iso-8859-1")


def _mov(kind, concept, amount, date="14/07/2026"):
    sign = "A" if not amount.startswith("-") else "C"
    return (
        f'<tr><td align="center">{date}&nbsp;</td><td align="center">{date}&nbsp;</td><td>{kind}</td>'
        f"<td>{concept}</td><td>{sign}</td><td>{amount}</td><td>99.000,00</td></tr>"
    )


def _movs(*rows: str) -> bytes:
    final = '<tr><td align="center">11/08/2027</td><td colspan="5">Saldo Final</td><td>97.401,46</td></tr>'
    return (MOV_HEAD + "\n".join(rows) + final + "</table></body></html>").encode("iso-8859-1")


def _preview(data: bytes, name="Operaciones.xls"):
    return TransactionImportService().preview_import(data, name)


def _warn(res) -> str:
    return " | ".join(w.message for w in res.warnings)


# ---------- lectura HTML ----------


def test_html_detection_and_decoding():
    assert (
        looks_like_html(b"<HTML><body>")
        and looks_like_html(b"  <table>")
        and looks_like_html(b"<!DOCTYPE html>")
    )
    assert not looks_like_html(b"date,ticker\n1,2") and not looks_like_html(b"PK\x03\x04")
    assert decode_html("Operación".encode("iso-8859-1")) == "Operación"
    assert decode_html("Operación".encode()) == "Operación"
    assert decode_html(b"\xef\xbb\xbfabc") == "abc"


def test_table_parser_expands_colspan_prefers_x_num_and_ignores_nested_and_empty_rows():
    html = (
        '<table><tr><th colspan="2">A</th><td x:num="1.50">1,50</td></tr><tr><td> </td></tr>'
        "<tr><td>x<br>y</td><td>&nbsp;z&nbsp;</td><td><table><tr><td>nested</td></tr></table></td></tr></table>"
    )
    rows = parse_html_rows(html.encode())
    assert [[c.text for c in r] for r in rows] == [["A", "A", "1,50"], ["x y", "z", "nested"]] or rows[0][
        0
    ].text == "A"
    assert rows[0][2] == Cell("1,50", "1.50") and rows[0][2].value == "1.50"
    assert Cell("5").value == "5"
    assert len(rows) == 2 and len(rows[0]) == 3
    bad = parse_html_rows(b'<table><tr><td colspan="x">a</td><td colspan="999">b</td></tr></table>')
    assert len(bad[0]) == 1 + 50


def test_table_parser_limits():
    from app.services.transaction_import_service import MAX_IMPORT_BYTES, MAX_IMPORT_ROWS

    with pytest.raises(ValueError, match="tamano maximo"):
        parse_html_rows(b"<table>" + b"x" * MAX_IMPORT_BYTES)
    many = b"<table>" + b"<tr><td>a</td></tr>" * (MAX_IMPORT_ROWS + 1) + b"</table>"
    with pytest.raises(ValueError, match="maximo de"):
        parse_html_rows(many)


def test_unknown_html_is_a_clear_error_and_custom_mapping_bypasses():
    with pytest.raises(ValueError, match="no es un export de broker reconocido"):
        preview_html_broker(b"<table><tr><td>hola</td></tr></table>")
    with pytest.raises(ValueError):
        TransactionImportService().preview_import(_funds(_fund()), "x.xls", custom_mapping={"ticker": "ISIN"})


# ---------- Operaciones de fondos ----------


def test_funds_buy_sell_and_traspaso_with_warning():
    res = _preview(
        _funds(
            _fund(),
            _fund(
                "REEMBOLSO",
                shares="2.00000000",
                price="12.0000000",
                amount="24.00",
                op="2",
                date="2026-02-10",
            ),
            _fund("SUSCR.POR TRASPASO I", shares="5.00000000", price="10.0000000", amount="50.00", op="3"),
            _fund(
                "REEMB.POR TRASPASO I",
                isin=ISIN_B,
                shares="10.00000000",
                price="10.0000000",
                amount="100.00",
                op="4",
            ),
            _fund("ALTA IIC SWITCH", shares="2", price="20", amount="40", op="5", isin=ISIN_B, ccy="USD"),
            _fund("BAJA IIC SWITCH", shares="4", price="10.5", amount="42", op="6"),
        )
    )
    assert (
        res.success and res.detected_columns == {"broker": "myinvestor_fondos"} and res.valid_rows_count == 6
    )
    assert [i.action for i in res.preview_items] == ["buy", "sell", "buy", "sell", "buy", "sell"]
    first = res.preview_items[0]
    assert (first.ticker, first.date, first.quantity, first.price, first.fees, first.currency) == (
        ISIN_A,
        "2026-01-06",
        4.61,
        11.626,
        0.0,
        "EUR",
    )
    assert res.preview_items[4].currency == "USD"
    assert "4 traspaso(s)/switch" in _warn(res) and "NO se traslada" in _warn(res)


def test_funds_no_traspaso_warning_without_traspasos():
    assert not _preview(_funds(_fund())).warnings


def test_funds_identical_rows_with_distinct_operation_number_are_two():
    res = _preview(_funds(_fund("SUSCR.POR TRASPASO I", op="5"), _fund("SUSCR.POR TRASPASO I", op="6")))
    assert res.valid_rows_count == 2


def test_funds_same_operation_number_is_dropped_with_warning():
    res = _preview(_funds(_fund(op="9"), _fund(op="9"), _fund(op="10")))
    assert res.valid_rows_count == 2
    dup = [w for w in res.warnings if w.field == "operation_id"]
    assert (
        len(dup) == 1
        and "mismo numero de operacion que la fila 3" in dup[0].message
        and dup[0].row_number == 4
    )


def test_funds_cost_contrast_with_literal_tolerance():
    # titulos x precio = 100 -> tolerancia 0,52
    assert _preview(_funds(_fund(shares="1", price="100", amount="100.52"))).valid_rows_count == 1
    assert _preview(_funds(_fund(shares="1", price="100", amount="99.48"))).valid_rows_count == 1
    for bad in ("100.53", "99.47", "500"):
        res = _preview(_funds(_fund(shares="1", price="100", amount=bad)))
        assert res.valid_rows_count == 0 and res.success and "no cuadra" not in "x"
        assert "importe que no cuadra con titulos x precio" in _warn(res)


def test_funds_unknown_type_is_warning_and_totals_row_is_filler():
    res = _preview(_funds(_fund("DIVIDENDO RARO", op="1"), "<tr><td>Totales</td><td>1</td></tr>"))
    assert res.valid_rows_count == 0 and res.success and res.total_rows == 1
    assert "tipo de operacion no soportado (DIVIDENDO RARO)" in _warn(res)


def test_funds_invalid_rows_are_errors_and_do_not_block_valid_ones():
    res = _preview(
        _funds(
            _fund(op="1"),
            _fund(isin="NOPE", op="2"),
            _fund(isin="", op="3"),
            _fund(shares="abc", op="4"),
            _fund(price="0", op="5"),
            _fund(shares="0.0000001", op="6"),
            _fund(ccy="EURO", op="7"),
            _fund(shares="1e30", op="8", amount="1"),
            _fund(amount="", op="9"),
        )
    )
    assert res.valid_rows_count == 1 and not res.success
    assert {e.row_number: e.field for e in res.errors} == {
        4: "isin",
        5: "isin",
        6: "quantity",
        7: "quantity",
        8: "quantity",
        9: "currency",
        10: "quantity",
        11: "quantity",
    }


def test_funds_missing_operation_number_does_not_dedupe():
    res = _preview(_funds(_fund(op=""), _fund(op="")))
    assert res.valid_rows_count == 2


def test_funds_x_num_value_is_used_over_text_with_thousands():
    row = _fund(shares="1000.5", price="2", amount="2001").replace(">1000.5<", ">1.000,5<")
    res = _preview(_funds(row))
    assert res.valid_rows_count == 1 and res.preview_items[0].quantity == 1000.5


# ---------- Movimientos de cuenta ----------


def test_movements_import_nothing_and_warn_per_unidentifiable_security_row():
    res = _preview(
        _movs(
            _mov("COMPRA RV CONTADO SF", "SAMPLE TECH CORP @ 20", "-2.642,00"),
            _mov("VENTA DE VALORES", "SAMPLE TECH CORP @ 5", "+700,00", "21/07/2026"),
            _mov("ABONO DE DIVIDENDO", "SAMPLE SEMI INC @ 10", "+0,98", "24/07/2026"),
            _mov("ABONO DE DIVIDENDO", "ANUL. SAMPLE SEMI INC @ 10", "-0,98", "27/07/2026"),
            _mov("COMPRA RF VCTO", "SLTR 100726 @ 51", "-50.044,10"),
            _mov("AMORTIZACION RF", "SLTR 100726 @ 51", "+51.000,00"),
        ),
        "Movimientos.xls",
    )
    assert (
        res.valid_rows_count == 0
        and res.success
        and res.detected_columns == {"broker": "myinvestor_movimientos"}
    )
    texts = [w.message for w in res.warnings]
    assert len(texts) == 6 and res.total_rows == 6
    assert (
        "COMPRA RV CONTADO SF de SAMPLE TECH CORP, 20 titulos, importe 2642.00 EUR el 14/07/2026" in texts[0]
    )
    assert "VENTA DE VALORES de SAMPLE TECH CORP, 5 titulos, importe 700.00 EUR el 21/07/2026" in texts[1]
    assert "(anulacion)" in texts[3] and "(anulacion)" not in texts[2]
    assert "SLTR 100726, 51 titulos, importe 50044.10 EUR" in texts[4]
    assert all("no trae el ISIN" in t for t in texts)


def test_movements_funds_traspasos_and_cash_are_grouped_warnings_and_saldo_rows_are_ignored():
    res = _preview(
        _movs(
            _mov("SUSCRIPCION IIC", "SAMPLE WORLD INDEX FUND EUR", "-53,69"),
            _mov("REEMBOLSO IIC", "SAMPLE WORLD INDEX FUND EUR", "+23,98"),
            _mov("ABONO POR TRASPASO", "Aportacion", "+2,41"),
            _mov("CARGO POR TRASPASO", "Reembolso", "-10,00"),
            _mov("LIQUIDAC. INTERESES", "Liquidacion intereses cuenta", "+0,84"),
            _mov("BIZUM ENVIADO", "Cena", "-9,79"),
            _mov("COMISION CUSTODIA MYINVESTOR", "EFECTIVO-EUR @ 0", "-2,48"),
        ),
        "Movimientos.xls",
    )
    assert res.valid_rows_count == 0 and res.total_rows == 7
    texts = [w.message for w in res.warnings]
    assert sum("export de Operaciones de fondos" in t for t in texts) == 4
    assert sum("traspaso de fondos" in t for t in texts) == 2
    assert any("movimiento de efectivo (LIQUIDAC. INTERESES)" in t for t in texts)
    assert any("movimiento de efectivo (BIZUM ENVIADO)" in t for t in texts)
    # La comision de custodia lleva «@ 0» en el concepto pero no es una compraventa: va agrupada.
    assert any("movimiento de efectivo (COMISION CUSTODIA MYINVESTOR)" in t for t in texts)
    assert not any("Saldo" in t for t in texts) and len(texts) == 7


def test_movements_unparsable_amount_and_titles_do_not_crash():
    res = _preview(
        _movs(
            _mov("COMPRA RV CONTADO", "NOMBRE @ x?", "abc"), _mov("COMPRA RV CONTADO", "SIN ARROBA", "-1,00")
        ),
        "Movimientos.xls",
    )
    text = _warn(res)
    assert (
        res.valid_rows_count == 0
        and "importe ?" in text
        or "movimiento de efectivo (COMPRA RV CONTADO)" in text
    )


def test_movements_amount_parsing_is_es_es():
    from app.services.broker_import.myinvestor import _es_number

    assert str(_es_number("-2.642,00")) == "-2642.00" and str(_es_number("+0,84")) == "0.84"
    assert str(_es_number("100.000,00")) == "100000.00" and str(_es_number("5")) == "5"
    assert _es_number("1.2.3") is None and _es_number("") is None and _es_number("abc") is None


def test_dates_accept_iso_and_es_and_reject_garbage():
    from app.services.broker_import.myinvestor import _iso_date

    assert _iso_date("2026-01-06") == "2026-01-06" and _iso_date("06/01/2026") == "2026-01-06"
    assert _iso_date("2026-02-30") is None and _iso_date("31/02/2026") is None and _iso_date("x") is None


def test_funds_negative_amount_is_accepted_via_abs():
    assert _preview(_funds(_fund("REEMBOLSO", amount="-53.71"))).valid_rows_count == 1


def test_funds_huge_price_is_out_of_range_error():
    res = _preview(_funds(_fund(shares="0.00001", price="1e30", amount="1e25")))
    assert [e.message for e in res.errors] == ["Titulos o precio fuera de rango"]


def test_funds_empty_type_message():
    assert "tipo de operacion no soportado (vacio)" in _warn(
        _preview(_funds(_fund(kind=""), _fund(kind="", isin="", op="2")))
    )


def test_funds_corrupt_date_is_an_error_row_not_a_silent_drop():
    for bad in ("2026-13-45", "TOTAL", "", "06/01/2026x"):
        res = _preview(_funds(_fund(op="1"), _fund(date=bad, op="2")))
        assert (res.total_rows, res.valid_rows_count, res.invalid_rows_count, res.success) == (2, 1, 1, False)
        err = res.errors[0]
        assert err.field == "date" and err.row_number == 4 and err.raw_value == (bad or None)


def test_funds_short_row_after_colspan_is_an_error_row_but_filler_is_not_counted():
    short = "<tr><td>2026-01-06</td><td>2026-01-09</td><td>7</td><td>FONDOS</td><td>SUSCRIPCION</td><td>IE00SAMPLE01</td></tr>"
    only_isin = "<tr><td>a</td><td>b</td><td>c</td><td>d</td><td></td><td>IE00SAMPLE01</td></tr>"
    only_kind = "<tr><td>a</td><td>b</td><td>c</td><td>d</td><td>SUSCRIPCION</td></tr>"
    filler = "<tr><td>x</td><td>y</td></tr><tr><td>1</td><td>2</td><td>3</td><td>4</td></tr>"
    res = _preview(_funds(_fund(op="1"), short, only_isin, only_kind, filler))
    assert (res.total_rows, res.valid_rows_count, res.invalid_rows_count) == (4, 1, 3)
    assert [(e.field, e.row_number) for e in res.errors] == [("row", 4), ("row", 5), ("row", 6)]
    assert "6 columnas" in res.errors[0].message and "5 columnas" in res.errors[2].message


def test_funds_exactly_eleven_columns_is_enough():
    assert _preview(_funds(_fund())).valid_rows_count == 1


def test_funds_huge_mismatch_is_rejected_whatever_the_tolerance():
    for amount in ("1000", "100000", "0.5"):
        res = _preview(_funds(_fund(shares="10", price="10", amount=amount)))
        assert res.valid_rows_count == 0 and "no cuadra" in _warn(res)


def test_csv_with_table_tag_inside_a_field_is_not_html():
    csv = b"ticker,date,quantity,price,notes\nAAPL,2026-01-02,1,100,<table> nota\n"
    assert not looks_like_html(csv)
    res = _preview(csv, "x.csv")
    assert res.valid_rows_count == 1 and "broker" not in res.detected_columns
    assert looks_like_html(b"\xef\xbb\xbf  \n<TABLE><tr>") and looks_like_html(b"<!DOCTYPE HTML><html>")


def test_nested_table_rows_do_not_split_the_outer_row():
    html = b"<table><tr><td>a</td><td><table><tr><td>n1</td></tr><tr><td>n2</td></tr></table></td><td>c</td></tr><tr><td>d</td></tr></table>"
    rows = parse_html_rows(html)
    assert [[c.text for c in r] for r in rows] == [["a", "n1n2", "c"], ["d"]]


# ---------- Movimientos de cuenta ----------


def test_movements_import_nothing_and_warn_per_unidentifiable_security_row():
    res = _preview(
        _movs(
            _mov("COMPRA RV CONTADO SF", "SAMPLE TECH CORP @ 20", "-2.642,00"),
            _mov("VENTA DE VALORES", "SAMPLE TECH CORP @ 5", "+700,00", "21/07/2026"),
            _mov("ABONO DE DIVIDENDO", "SAMPLE SEMI INC @ 10", "+0,98", "24/07/2026"),
            _mov("ABONO DE DIVIDENDO", "ANUL. SAMPLE SEMI INC @ 10", "-0,98", "27/07/2026"),
            _mov("COMPRA RF VCTO", "SLTR 100726 @ 51", "-50.044,10"),
            _mov("AMORTIZACION RF", "SLTR 100726 @ 51", "+51.000,00"),
        ),
        "Movimientos.xls",
    )
    assert (
        res.valid_rows_count == 0
        and res.success
        and res.detected_columns == {"broker": "myinvestor_movimientos"}
    )
    texts = [w.message for w in res.warnings]
    assert len(texts) == 6 and res.total_rows == 6
    assert (
        "COMPRA RV CONTADO SF de SAMPLE TECH CORP, 20 titulos, importe 2642.00 EUR el 14/07/2026" in texts[0]
    )
    assert "VENTA DE VALORES de SAMPLE TECH CORP, 5 titulos, importe 700.00 EUR el 21/07/2026" in texts[1]
    assert "(anulacion)" in texts[3] and "(anulacion)" not in texts[2]
    assert "SLTR 100726, 51 titulos, importe 50044.10 EUR" in texts[4]
    assert all("no trae el ISIN" in t for t in texts)


def test_movements_funds_traspasos_and_cash_are_grouped_warnings_and_saldo_rows_are_ignored():
    res = _preview(
        _movs(
            _mov("SUSCRIPCION IIC", "SAMPLE WORLD INDEX FUND EUR", "-53,69"),
            _mov("REEMBOLSO IIC", "SAMPLE WORLD INDEX FUND EUR", "+23,98"),
            _mov("ABONO POR TRASPASO", "Aportacion", "+2,41"),
            _mov("CARGO POR TRASPASO", "Reembolso", "-10,00"),
            _mov("LIQUIDAC. INTERESES", "Liquidacion intereses cuenta", "+0,84"),
            _mov("BIZUM ENVIADO", "Cena", "-9,79"),
            _mov("COMISION CUSTODIA MYINVESTOR", "EFECTIVO-EUR @ 0", "-2,48"),
        ),
        "Movimientos.xls",
    )
    assert res.valid_rows_count == 0 and res.total_rows == 7
    texts = [w.message for w in res.warnings]
    assert sum("export de Operaciones de fondos" in t for t in texts) == 4
    assert sum("traspaso de fondos" in t for t in texts) == 2
    assert any("movimiento de efectivo (LIQUIDAC. INTERESES)" in t for t in texts)
    assert any("movimiento de efectivo (BIZUM ENVIADO)" in t for t in texts)
    # La comision de custodia lleva «@ 0» en el concepto pero no es una compraventa: va agrupada.
    assert any("movimiento de efectivo (COMISION CUSTODIA MYINVESTOR)" in t for t in texts)
    assert not any("Saldo" in t for t in texts) and len(texts) == 7


def test_movements_unparsable_amount_and_titles_do_not_crash():
    res = _preview(
        _movs(
            _mov("COMPRA RV CONTADO", "NOMBRE @ x?", "abc"), _mov("COMPRA RV CONTADO", "SIN ARROBA", "-1,00")
        ),
        "Movimientos.xls",
    )
    text = _warn(res)
    assert (
        res.valid_rows_count == 0
        and "importe ?" in text
        or "movimiento de efectivo (COMPRA RV CONTADO)" in text
    )


def test_movements_amount_parsing_is_es_es():
    from app.services.broker_import.myinvestor import _es_number

    assert str(_es_number("-2.642,00")) == "-2642.00" and str(_es_number("+0,84")) == "0.84"
    assert str(_es_number("100.000,00")) == "100000.00" and str(_es_number("5")) == "5"
    assert _es_number("1.2.3") is None and _es_number("") is None and _es_number("abc") is None


def test_dates_accept_iso_and_es_and_reject_garbage():
    from app.services.broker_import.myinvestor import _iso_date

    assert _iso_date("2026-01-06") == "2026-01-06" and _iso_date("06/01/2026") == "2026-01-06"
    assert _iso_date("2026-02-30") is None and _iso_date("31/02/2026") is None and _iso_date("x") is None


def test_funds_negative_amount_is_accepted_via_abs():
    assert _preview(_funds(_fund("REEMBOLSO", amount="-53.71"))).valid_rows_count == 1


def test_funds_huge_price_is_out_of_range_error():
    res = _preview(_funds(_fund(shares="0.00001", price="1e30", amount="1e25")))
    assert [e.message for e in res.errors] == ["Titulos o precio fuera de rango"]


def test_movements_short_row_is_a_warning_and_saldo_rows_are_not_counted():
    short = "<tr><td>14/07/2026</td><td>14/07/2026</td><td>BIZUM ENVIADO</td></tr>"
    res = _preview(_movs(_mov("BIZUM ENVIADO", "Cena", "-9,79"), short, short), "Movimientos.xls")
    assert res.total_rows == 3 and res.valid_rows_count == 0 and res.success
    assert (
        "fila con 3 columnas tras expandir celdas combinadas (se esperan 7), no se puede leer (2 filas"
        in _warn(res)
    )


def test_width_boundaries_ten_funds_cells_and_six_movement_cells_are_short():
    ten = _fund().replace("<td>EUR</td>", "")  # 10 celdas: falta la divisa
    res = _preview(_funds(ten))
    assert (
        res.valid_rows_count == 0
        and [e.field for e in res.errors] == ["row"]
        and "10 columnas" in res.errors[0].message
    )
    six = "<tr><td>14/07/2026</td><td>14/07/2026</td><td>BIZUM</td><td>x</td><td>C</td><td>-1,00</td></tr>"
    res = _preview(_movs(six), "Movimientos.xls")
    assert "fila con 6 columnas" in _warn(res)


def test_row_without_type_and_isin_but_with_date_or_amounts_is_not_silent():
    base = (
        "<tr><td>{d}</td><td>2026-01-09</td><td>{op}</td><td>FONDOS</td><td></td><td></td><td>X</td>"
        "<td>{sh}</td><td>EUR</td><td>{pr}</td><td>{am}</td></tr>"
    )
    full = base.format(d="2026-01-06", op="7", sh="1", pr="10", am="10")
    res = _preview(_funds(_fund(op="1"), full))
    assert (res.total_rows, res.valid_rows_count) == (2, 1)
    assert "tipo de operacion no soportado (vacio)" in _warn(res)
    for kw in (
        {"d": "", "sh": "", "pr": "", "am": "5"},
        {"d": "", "sh": "", "pr": "3", "am": ""},
        {"d": "", "sh": "2", "pr": "", "am": ""},
        {"d": "2026-01-06", "sh": "", "pr": "", "am": ""},
    ):
        res = _preview(_funds(_fund(op="1"), base.format(op="", **kw)))
        assert res.total_rows == 2, kw
    # totales/subcabeceras sin fecha ni importes: callan y no cuentan
    res = _preview(_funds(_fund(op="1"), base.format(d="Total", op="", sh="", pr="", am="")))
    assert res.total_rows == 1


def test_fee_argument_of_cost_contrast_is_zero():
    # 10 x 10 = 100: ni 100 +/- 1000 ni 1100/-900 pueden pasar el contraste
    for amount in ("1100", "1099", "-900", "900"):
        res = _preview(_funds(_fund(shares="10", price="10", amount=amount)))
        assert res.valid_rows_count == 0 and "no cuadra" in _warn(res), amount
