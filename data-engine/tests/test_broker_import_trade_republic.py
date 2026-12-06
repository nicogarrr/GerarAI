"""Importador de Trade Republic: fixtures sinteticas con la cabecera de 23 columnas."""

from __future__ import annotations

import pytest

from app.services.broker_import import detect_broker_parser
from app.services.broker_import.common import SkipLedger, cell_getter, header_index
from app.services.transaction_import_service import TransactionImportService

HEADER = (
    "datetime,date,account_type,category,type,asset_class,name,symbol,shares,price,amount,fee,tax,"
    "currency,original_amount,original_currency,fx_rate,description,transaction_id,counterparty_name,"
    "counterparty_iban,payment_reference,mcc_code"
)
COLS = HEADER.split(",")
ISIN_A, ISIN_B = "US0378331005", "IE00B4L5Y983"


def _row(**kw) -> str:
    base = dict.fromkeys(COLS, "")
    base.update(kw)
    return ",".join(f'"{base[c]}"' for c in COLS)


def _csv(*rows: str, header: str = HEADER, bom: bool = False) -> bytes:
    text = "\n".join([header, *rows]) + "\n"
    return (("\ufeff" if bom else "") + text).encode("utf-8")


def _buy(**kw):
    d = dict(
        datetime="2026-03-10T09:15:00Z",
        date="2026-03-10",
        account_type="DEFAULT",
        category="TRADING",
        type="BUY",
        asset_class="STOCK",
        name="Apple",
        symbol=ISIN_A,
        shares="2",
        price="150.5",
        amount="-301",
        fee="-1",
        tax="",
        currency="EUR",
        transaction_id="t-1",
    )
    d.update(kw)
    return _row(**d)


def _preview(*rows, filename="cualquier_cosa.csv", **kw):
    return TransactionImportService().preview_import(_csv(*rows, **kw), filename)


def _warn_text(res) -> str:
    return " | ".join(w.message for w in res.warnings)


def test_detects_by_headers_not_by_filename():
    headers = HEADER.split(",")
    assert detect_broker_parser(headers).name == "trade_republic"
    assert detect_broker_parser([h.upper() for h in headers]).name == "trade_republic"
    assert detect_broker_parser(["date", "ticker", "quantity", "price"]) is None
    # Sin las tres columnas distintivas no es Trade Republic.
    assert detect_broker_parser([h for h in headers if h != "counterparty_name"]) is None
    assert detect_broker_parser([h for h in headers if h != "asset_class"]) is None
    assert detect_broker_parser([h for h in headers if h != "transaction_id"]) is None
    res = _preview(_buy(), filename="nombre_que_no_dice_nada.txt")
    assert res.detected_columns == {"broker": "trade_republic"}


def test_buy_and_sell_become_positive_quantities_with_fee():
    res = _preview(
        _buy(),
        _buy(
            type="SELL",
            shares="-1",
            price="160",
            amount="160",
            fee="-1.25",
            transaction_id="t-2",
            date="2026-04-01",
            datetime="2026-04-01T10:00:00Z",
        ),
    )
    assert res.success and res.valid_rows_count == 2 and res.invalid_rows_count == 0
    buy, sell = res.preview_items
    assert (buy.ticker, buy.date, buy.action, buy.quantity, buy.price, buy.fees, buy.currency) == (
        ISIN_A,
        "2026-03-10",
        "buy",
        2.0,
        150.5,
        1.0,
        "EUR",
    )
    assert (sell.action, sell.quantity, sell.price, sell.fees, sell.date) == (
        "sell",
        1.0,
        160.0,
        1.25,
        "2026-04-01",
    )
    assert (buy.row_number, sell.row_number) == (2, 3)


def test_missing_fee_is_zero_and_funds_and_crypto_are_imported():
    res = _preview(
        _buy(asset_class="FUND", symbol=ISIN_B, fee="", transaction_id="a"),
        _buy(asset_class="CRYPTO", symbol="XF000BTC0017", transaction_id="b"),
    )
    assert res.valid_rows_count == 2 and res.preview_items[0].fees == 0.0


def test_date_falls_back_to_datetime_and_rejects_garbage():
    ok = _preview(_buy(date="", datetime="2026-05-02T08:00:00Z"))
    assert ok.preview_items[0].date == "2026-05-02"
    bad = _preview(_buy(date="10/03/2026", datetime="x"))
    assert not bad.success and bad.errors[0].field == "date" and bad.valid_rows_count == 0
    impossible = _preview(_buy(date="2026-02-30"))
    assert impossible.errors[0].field == "date"


def test_dividend_imports_received_amount_and_warns_about_tax():
    res = _preview(
        _row(
            date="2026-06-01",
            datetime="2026-06-01T00:00:00Z",
            category="CASH",
            type="DIVIDEND",
            asset_class="STOCK",
            symbol=ISIN_A,
            amount="12.34",
            tax="-1.85",
            currency="EUR",
            original_amount="14.5",
            original_currency="USD",
            transaction_id="d-1",
        )
    )
    item = res.preview_items[0]
    assert (item.action, item.quantity, item.price, item.currency, item.ticker) == (
        "dividend",
        1.0,
        12.34,
        "EUR",
        ISIN_A,
    )
    assert "NO se suma la retencion" in _warn_text(res)


def test_dividend_negative_or_zero_is_skipped_with_a_warning():
    res = _preview(
        _row(
            date="2026-06-01",
            category="CASH",
            type="DIVIDEND",
            symbol=ISIN_A,
            amount="-3",
            transaction_id="d-2",
        ),
        _row(
            date="2026-06-02",
            category="CASH",
            type="DIVIDEND",
            symbol=ISIN_A,
            amount="0",
            tax="2",
            transaction_id="d-3",
        ),
    )
    assert res.valid_rows_count == 0 and res.success
    text = _warn_text(res)
    assert "DIVIDEND negativo" in text and "sin importe" in text


def test_cash_noise_is_aggregated_per_type_and_never_silent():
    cash = [
        _row(
            date=f"2026-01-0{i}",
            category="CASH",
            type="CARD_TRANSACTION",
            amount="-5",
            counterparty_name="Bar Pepe",
            counterparty_iban="ES9121000418450200051332",
            transaction_id=f"c-{i}",
        )
        for i in range(1, 4)
    ]
    res = _preview(
        *cash,
        _row(
            date="2026-01-09", category="CASH", type="CUSTOMER_INPAYMENT", amount="100", transaction_id="c-9"
        ),
    )
    assert res.valid_rows_count == 0 and res.success
    texts = [w.message for w in res.warnings]
    assert len(texts) == 2
    assert "CASH/CARD_TRANSACTION" in texts[0] and "3 filas, la primera es la 2" in texts[0]
    assert "CASH/CUSTOMER_INPAYMENT" in texts[1] and "filas" not in texts[1]
    # Ni IBAN ni contrapartes viajan en los avisos.
    blob = _warn_text(res) + repr([w.raw_value for w in res.warnings])
    assert "ES9121" not in blob and "Pepe" not in blob


def test_corporate_actions_and_other_trading_types_are_warned():
    res = _preview(
        _row(
            date="2026-02-01", category="CORPORATE_ACTION", type="SPLIT", symbol=ISIN_A, transaction_id="x1"
        ),
        _row(
            date="2026-02-02",
            category="TRADING",
            type="SAVINGSPLAN_EXECUTED",
            asset_class="FUND",
            symbol=ISIN_B,
            transaction_id="x2",
        ),
        _row(date="2026-02-03", category="DELIVERY", type="TRANSFER", symbol=ISIN_B, transaction_id="x3"),
    )
    assert res.valid_rows_count == 0
    text = _warn_text(res)
    assert (
        "CORPORATE_ACTION/SPLIT" in text
        and "TRADING/SAVINGSPLAN_EXECUTED" in text
        and "DELIVERY/TRANSFER" in text
    )
    assert text.count("revisa tu posicion a mano") == 3
    # Fila sin categoria ni tipo: se avisa como «sin tipo», no se pierde.
    blank = _preview(_row(date="2026-02-04", transaction_id="x4"))
    assert "sin tipo" in _warn_text(blank)


def test_rows_without_amount_are_not_invented():
    res = _preview(
        _buy(amount="", transaction_id="o-1"),  # OTC / OPV
        _buy(amount="0", transaction_id="o-2"),  # regalo / staking
        _buy(amount="  ", transaction_id="o-3"),
    )
    assert res.valid_rows_count == 0 and res.success
    assert "3 filas" in _warn_text(res) and "no se inventa el coste" in _warn_text(res)


def test_unsupported_asset_classes_are_warned_not_imported():
    res = _preview(
        _buy(asset_class="DERIVATIVE", transaction_id="k1"), _buy(asset_class="BOND", transaction_id="k2")
    )
    assert res.valid_rows_count == 0
    text = _warn_text(res)
    assert "DERIVATIVE" in text and "BOND" in text


def test_duplicate_transaction_id_in_the_file_is_dropped_with_warning():
    res = _preview(_buy(), _buy(), _buy(transaction_id="t-2"))
    assert res.valid_rows_count == 2
    assert [w.row_number for w in res.warnings if w.field == "transaction_id"] == [3]
    assert "mismo transaction_id que la fila 2" in _warn_text(res)


def test_missing_transaction_id_does_not_dedupe_or_fail():
    res = _preview(_buy(transaction_id=""), _buy(transaction_id="", shares="3", amount="-451.5"))
    assert res.valid_rows_count == 2


def test_invalid_rows_become_errors_and_do_not_block_the_valid_ones():
    res = _preview(
        _buy(transaction_id="e1"),
        _buy(symbol="", transaction_id="e2"),
        _buy(symbol="NOT AN ISIN!!", transaction_id="e3"),
        _buy(shares="", transaction_id="e4"),
        _buy(price="0", transaction_id="e5"),
        _buy(shares="0.0000001", transaction_id="e6"),
        _buy(currency="EURO", transaction_id="e7"),
    )
    assert not res.success and res.valid_rows_count == 1 and res.invalid_rows_count == 6
    assert {e.row_number: e.field for e in res.errors} == {
        3: "symbol",
        4: "symbol",
        5: "shares",
        6: "shares",
        7: "shares",
        8: "currency",
    }


def test_out_of_range_values_are_rejected():
    res = _preview(
        _buy(shares="1e30", transaction_id="r1"),
        _buy(price="100000000000000", transaction_id="r2"),
        _buy(fee="-1000000000000000000", transaction_id="r3"),
        _row(
            date="2026-06-01",
            category="CASH",
            type="DIVIDEND",
            symbol=ISIN_A,
            amount="100000000000000",
            transaction_id="r4",
        ),
    )
    assert res.valid_rows_count == 0 and res.invalid_rows_count == 4


def test_decimal_comma_bom_and_semicolon_variants_parse_the_same():
    point = _preview(_buy(shares="0.5", price="123.45", amount="-61.73", fee="-1"), bom=True)
    comma = _preview(_buy(shares="0,5", price="123,45", amount="-61,73", fee="-1"), bom=True)
    assert point.preview_items[0].quantity == comma.preview_items[0].quantity == 0.5
    assert point.preview_items[0].price == comma.preview_items[0].price == 123.45
    semi = _csv(
        _buy(shares="0,5", price="123,45", amount="-61,73").replace('","', '";"'),
        header=HEADER.replace(",", ";"),
    ).decode()
    res = TransactionImportService().preview_import(semi.encode(), "x.csv")
    assert res.valid_rows_count == 1 and res.preview_items[0].price == 123.45


def test_trade_tax_column_is_flagged_once_and_zero_tax_is_not():
    with_tax = _preview(_buy(tax="-0.5", transaction_id="a"), _buy(tax="-0.7", transaction_id="b"))
    assert [w.field for w in with_tax.warnings].count("tax") == 1
    assert "no es comision" in _warn_text(with_tax)
    clean = _preview(_buy(tax="0", transaction_id="a"), _buy(tax="", transaction_id="b"))
    assert not clean.warnings


def test_custom_mapping_bypasses_the_broker_parser():
    res = TransactionImportService().preview_import(
        _csv(_buy()), "x.csv", custom_mapping={"ticker": "symbol"}
    )
    assert res.detected_columns.get("broker") is None


def test_generic_csv_is_unaffected():
    res = TransactionImportService().preview_import(
        b"date,ticker,quantity,price\n2026-01-02,AAPL,3,10\n", "g.csv"
    )
    assert res.valid_rows_count == 1 and "broker" not in res.detected_columns


def test_short_rows_do_not_crash():
    res = _preview("2026-01-01,2026-01-01")
    assert res.valid_rows_count == 0 and res.warnings


def test_common_helpers():
    ledger = SkipLedger()
    assert ledger.warnings() == []
    ledger.add("f", "motivo", 7)
    ledger.add("f", "motivo", 9)
    w = ledger.warnings()
    assert len(w) == 1 and w[0].row_number == 7 and "2 filas, la primera es la 7" in w[0].message
    idx = header_index([" A ", "b", "a"])
    assert idx == {"a": 0, "b": 1}
    get = cell_getter([], [" x "], {"k": 0})
    assert get("k") == "x" and get("missing") == ""


@pytest.mark.parametrize("n", [1])
def test_file_is_not_retained(n):
    # El servicio es una funcion pura sobre bytes: sin estado entre llamadas.
    svc = TransactionImportService()
    a = svc.preview_import(_csv(_buy()), "a.csv")
    b = svc.preview_import(_csv(_buy()), "b.csv")
    assert a.model_dump() == b.model_dump()


def test_ambiguous_thousands_use_the_decimal_mark_of_the_whole_file():
    # «3,450» solo seria 3450 (miles); el resto del fichero escribe la coma decimal.
    res = _preview(_buy(shares="3,450", price="10,50", amount="-36,23", fee="-1,5"))
    assert res.preview_items[0].quantity == 3.45 and res.preview_items[0].fees == 1.5


def test_empty_currency_defaults_to_eur_and_foreign_currency_is_kept():
    assert _preview(_buy(currency="")).preview_items[0].currency == "EUR"
    assert _preview(_buy(currency="USD")).preview_items[0].currency == "USD"


def test_cash_and_portfolio_skips_use_different_reasons():
    cash = _preview(
        _row(date="2026-01-09", category="CASH", type="INTEREST_PAYMENT", amount="1", transaction_id="z1")
    )
    assert "no es una operacion de cartera" in _warn_text(cash) and "a mano" not in _warn_text(cash)
    port = _preview(_row(date="2026-01-09", category="TRADING", type="SPINOFF", transaction_id="z2"))
    assert "a mano" in _warn_text(port) and "no es una operacion de cartera" not in _warn_text(port)


def test_unreadable_amount_or_fee_is_an_error_not_a_silent_zero():
    bad_fee = _preview(_buy(fee="abc"))
    assert bad_fee.valid_rows_count == 0 and bad_fee.errors[0].field == "fee"
    bad_amount = _preview(_buy(amount="abc", transaction_id="u2"))
    assert bad_amount.valid_rows_count == 0 and bad_amount.errors[0].field == "amount"
    assert not bad_amount.warnings
    bad_div = _preview(
        _row(
            date="2026-06-01",
            category="CASH",
            type="DIVIDEND",
            symbol=ISIN_A,
            amount="x",
            transaction_id="u3",
        )
    )
    assert bad_div.errors[0].field == "amount"


def test_cost_must_match_shares_times_price_with_fee_in_or_out():
    ok = _preview(
        _buy(shares="2", price="100", amount="-200", fee="-1", transaction_id="c1"),  # sin comision
        _buy(
            shares="2", price="100", amount="-201", fee="-1", transaction_id="c2"
        ),  # comision dentro (compra)
        _buy(
            shares="2", price="100", amount="199", fee="-1", transaction_id="c3"
        ),  # comision descontada (venta)
    )
    assert ok.valid_rows_count == 3 and not ok.warnings


def test_cost_mismatch_is_warned_and_not_imported():
    res = _preview(_buy(shares="2", price="100", amount="-500", fee="-1"))
    assert res.valid_rows_count == 0 and res.success and not res.errors
    text = _warn_text(res)
    assert "no cuadra con cantidad x precio" in text and "sin contrastar" in text


def test_cost_tolerance_boundary_is_literal():
    # esperado 100: tolerancia = 0,02 + 0,5% = 0,52
    assert _preview(_buy(shares="1", price="100", amount="-100.52", fee="")).valid_rows_count == 1
    assert _preview(_buy(shares="1", price="100", amount="-100.53", fee="")).valid_rows_count == 0
    assert _preview(_buy(shares="1", price="100", amount="-99.48", fee="")).valid_rows_count == 1
    assert _preview(_buy(shares="1", price="100", amount="-99.47", fee="")).valid_rows_count == 0
    # la comision se suma o resta al esperado con el mismo margen
    assert _preview(_buy(shares="1", price="100", amount="-101.52", fee="-1")).valid_rows_count == 1
    assert _preview(_buy(shares="1", price="100", amount="-101.53", fee="-1")).valid_rows_count == 0
    assert _preview(_buy(shares="1", price="100", amount="-98.48", fee="-1")).valid_rows_count == 1
    assert _preview(_buy(shares="1", price="100", amount="-98.47", fee="-1")).valid_rows_count == 0


def test_price_in_original_currency_is_detected_by_the_original_amount():
    usd = _preview(
        _buy(
            shares="2",
            price="100",
            amount="-176.5",
            fee="",
            original_amount="-200",
            original_currency="USD",
            fx_rate="1.133",
        )
    )
    assert usd.valid_rows_count == 1 and usd.preview_items[0].currency == "USD"
    assert usd.preview_items[0].price == 100.0
    # Si cuadra con el importe de la cuenta, manda la divisa de la cuenta.
    eur = _preview(
        _buy(shares="2", price="100", amount="-200", fee="", original_amount="-200", original_currency="USD")
    )
    assert eur.preview_items[0].currency == "EUR"
    # Divisa original igual a la de la cuenta no rescata un importe que no cuadra.
    same = _preview(
        _buy(shares="2", price="100", amount="-500", fee="", original_amount="-200", original_currency="EUR")
    )
    assert same.valid_rows_count == 0 and "no cuadra" in _warn_text(same)
    # Ni el original sin divisa, ni sin importe original.
    assert (
        _preview(
            _buy(shares="2", price="100", amount="-500", fee="", original_amount="-200")
        ).valid_rows_count
        == 0
    )
    assert (
        _preview(
            _buy(shares="2", price="100", amount="-500", fee="", original_currency="USD")
        ).valid_rows_count
        == 0
    )
    # Divisa original no reconocida: aviso, no se importa.
    junk = _preview(
        _buy(
            shares="2", price="100", amount="-500", fee="", original_amount="-200", original_currency="XXXXX"
        )
    )
    assert junk.valid_rows_count == 0 and "divisa original no reconocida" in _warn_text(junk)
    odd = _preview(
        _buy(shares="2", price="100", amount="-500", fee="", original_amount="-200", original_currency="ZZZ")
    )
    assert odd.valid_rows_count == 0 and "divisa original no reconocida" in _warn_text(odd)


def test_buy_sell_with_wrong_or_empty_category_are_never_imported_nor_called_cash():
    res = _preview(
        _buy(category="", transaction_id="m1"),
        _buy(category="CASH", transaction_id="m2"),
        _buy(category="CORPORATE_ACTION", type="SELL", transaction_id="m3"),
    )
    assert res.valid_rows_count == 0 and res.success
    text = _warn_text(res)
    assert "BUY con categoria vacia distinta de TRADING" in text
    assert "BUY con categoria CASH distinta de TRADING" in text
    assert "SELL con categoria CORPORATE_ACTION distinta de TRADING" in text
    assert "movimiento de efectivo" not in text


def test_fee_in_account_currency_is_a_separate_fee_row_when_price_is_in_original_currency():
    res = _preview(
        _buy(
            shares="2",
            price="100",
            amount="-176.5",
            fee="-1",
            original_amount="-200",
            original_currency="USD",
        )
    )
    buy, fee = res.preview_items
    assert (buy.currency, buy.price, buy.fees) == ("USD", 100.0, 0.0)
    assert (fee.action, fee.quantity, fee.price, fee.currency, fee.ticker, fee.date, fee.fees) == (
        "fee",
        1.0,
        1.0,
        "EUR",
        ISIN_A,
        "2026-03-10",
        0.0,
    )
    assert buy.row_number == fee.row_number == 2
    # Sin comision no hay fila fee; con la cuenta cuadrando la comision va en la fila.
    assert (
        len(
            _preview(
                _buy(
                    shares="2",
                    price="100",
                    amount="-176.5",
                    fee="",
                    original_amount="-200",
                    original_currency="USD",
                )
            ).preview_items
        )
        == 1
    )
    inline = _preview(
        _buy(
            shares="2", price="100", amount="-201", fee="-1", original_amount="-200", original_currency="USD"
        )
    )
    assert (
        len(inline.preview_items) == 1
        and inline.preview_items[0].fees == 1.0
        and inline.preview_items[0].currency == "EUR"
    )


def test_original_amount_is_contrasted_against_shares_times_price():
    # Importe de la cuenta no cuadra y el original TAMPOCO: no se rescata.
    for original in ("-300", "-198.97", "-201.6"):
        res = _preview(
            _buy(
                shares="2",
                price="100",
                amount="-500",
                fee="",
                original_amount=original,
                original_currency="USD",
            )
        )
        assert res.valid_rows_count == 0 and "no cuadra con cantidad x precio" in _warn_text(res), original
    # Original positivo (venta) cuadra con el signo ignorado; limite de tolerancia literal (esperado 200: 1,02).
    sell = _preview(
        _buy(
            type="SELL",
            shares="-2",
            price="100",
            amount="176",
            fee="",
            original_amount="201.02",
            original_currency="USD",
        )
    )
    assert sell.valid_rows_count == 1 and sell.preview_items[0].currency == "USD"
    edge = _preview(
        _buy(
            shares="2", price="100", amount="-500", fee="", original_amount="-201.03", original_currency="USD"
        )
    )
    assert edge.valid_rows_count == 0


def test_unrecognized_original_currency_warning_has_field_and_message():
    res = _preview(
        _buy(shares="2", price="100", amount="-500", fee="", original_amount="-200", original_currency="ZZZ")
    )
    assert res.valid_rows_count == 0 and not res.errors
    (w,) = res.warnings
    assert w.field == "amount" and w.row_number == 2
    assert w.message == "Omitida: divisa original no reconocida: no se importa sin contrastar"


def test_original_amount_is_not_adjusted_by_the_fee_which_is_in_account_currency():
    # El original (USD) esta fuera de tolerancia salvo que se le sumara la comision (EUR): no se rescata.
    res = _preview(
        _buy(
            shares="2", price="100", amount="-500", fee="-5", original_amount="-205", original_currency="USD"
        )
    )
    assert res.valid_rows_count == 0 and "no cuadra con cantidad x precio" in _warn_text(res)
