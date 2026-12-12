"""Trade Republic: CSV de exportacion de transacciones (23 columnas, ingles).

Formato segun el parser abierto de DeclaRenta
(github.com/GeiserX/DeclaRenta, src/parsers/trade-republic.ts) y guias de
terceros: TR no publica el esquema. Deteccion por cabecera (transaction_id +
asset_class + counterparty_name). El parser lee por NOMBRE de columna, tolera
BOM y decimal con punto o coma, y no usa IBAN ni contrapartes.

Que se importa: BUY/SELL de acciones, fondos y cripto con cantidad, precio e
importe presentes; DIVIDEND con importe positivo (importe recibido en la
divisa de la cuenta; la columna ``tax`` NO se suma porque el extracto no dice
si el importe es bruto o neto: se avisa). Todo lo demas se avisa agrupado.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from app.services.broker_import.common import (
    SkipLedger,
    amount_matches,
    amount_mismatch,
    material_mismatch,
    mismatch_warning,
    cell_getter,
    file_decimal_mark,
    header_index,
    number_or_none,
)
from app.services.transaction_import_service import (
    _ISIN_RE,
    _MAX_NUMERIC_20_2,
    _MAX_NUMERIC_20_6,
    _MIN_STORED_QUANTITY,
    ParsedTransaction,
    RowValidationError,
    TransactionImportPreviewResponse,
    _is_ticker_shape,
    normalize_currency_cell,
)

_REQUIRED = {"transaction_id", "asset_class", "counterparty_name"}
_NUMERIC = ("shares", "price", "amount", "fee", "tax")
_IMPORTABLE_CLASSES = {"STOCK", "FUND", "CRYPTO"}
_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")


class TradeRepublicParser:
    name = "trade_republic"

    def matches(self, headers: list[str]) -> bool:
        return {h.strip().lower() for h in headers} >= _REQUIRED

    def parse(self, headers: list[str], rows: list[list[str]]) -> TransactionImportPreviewResponse:
        index = header_index(headers)
        mark = file_decimal_mark(rows, [index[c] for c in _NUMERIC if c in index])
        items: list[ParsedTransaction] = []
        errors: list[RowValidationError] = []
        skipped = SkipLedger()
        warnings: list[RowValidationError] = []
        seen_ids: dict[str, int] = {}
        tax_on_trades = tax_on_dividends = False

        for row_idx, row in enumerate(rows, start=2):
            get = cell_getter(headers, row, index)
            category, kind, asset_class = (
                get("category").upper(),
                get("type").upper(),
                get("asset_class").upper(),
            )
            is_trade = category == "TRADING" and kind in ("BUY", "SELL")
            if not is_trade and kind != "DIVIDEND":
                label = "/".join(p for p in (category, kind) if p) or "sin tipo"
                if kind in ("BUY", "SELL"):
                    # Compra/venta con categoria inesperada o vacia: no es
                    # efectivo, pero tampoco se importa sin la categoria TRADING.
                    reason = (
                        f"{kind} con categoria {category or 'vacia'} distinta de TRADING: "
                        "no se importa sin contrastar, anadela a mano"
                    )
                elif category in ("TRADING", "CORPORATE_ACTION", "DELIVERY"):
                    reason = f"operacion corporativa o de cartera no soportada ({label}); revisa tu posicion a mano"
                else:
                    reason = f"movimiento de efectivo ({label}), no es una operacion de cartera"
                skipped.add("type", reason, row_idx)
                continue

            tx_id = get("transaction_id")
            if tx_id:
                if tx_id in seen_ids:
                    warnings.append(
                        RowValidationError(
                            row_number=row_idx,
                            field="transaction_id",
                            message=f"Fila duplicada: mismo transaction_id que la fila {seen_ids[tx_id]}; se omite",
                        )
                    )
                    continue
                seen_ids[tx_id] = row_idx

            if is_trade and asset_class not in _IMPORTABLE_CLASSES:
                skipped.add(
                    "asset_class",
                    f"clase de activo no soportada ({asset_class or 'vacia'}) en {kind}",
                    row_idx,
                )
                continue

            symbol = get("symbol").upper()
            if not symbol or not (_ISIN_RE.fullmatch(symbol) or _is_ticker_shape(symbol)):
                errors.append(
                    RowValidationError(
                        row_number=row_idx,
                        field="symbol",
                        message="ISIN o simbolo ausente o no valido",
                        raw_value=symbol or None,
                    )
                )
                continue

            when = _DATE_RE.match(get("date") or get("datetime"))
            try:
                day = date(*(int(g) for g in when.groups())) if when else None
            except ValueError:
                day = None
            if day is None:
                errors.append(
                    RowValidationError(
                        row_number=row_idx,
                        field="date",
                        message="Fecha no valida (se esperaba AAAA-MM-DD)",
                        raw_value=get("date") or get("datetime") or None,
                    )
                )
                continue

            try:
                currency = normalize_currency_cell(get("currency")) if get("currency") else "EUR"
            except ValueError as exc:
                errors.append(
                    RowValidationError(
                        row_number=row_idx, field="currency", message=str(exc), raw_value=get("currency")
                    )
                )
                continue

            amount = number_or_none(get("amount"), mark)
            if amount is None and get("amount"):
                errors.append(
                    RowValidationError(row_number=row_idx, field="amount", message="Importe no numerico")
                )
                continue
            if amount is None or amount == 0:
                skipped.add(
                    "amount",
                    f"{kind} sin importe (regalo, staking, OTC u OPV con el pago en otra fila): no se inventa el coste, anadela a mano",
                    row_idx,
                )
                continue

            if is_trade:
                shares, price = number_or_none(get("shares"), mark), number_or_none(get("price"), mark)
                fee = number_or_none(get("fee"), mark)
                if fee is None and get("fee"):
                    errors.append(
                        RowValidationError(row_number=row_idx, field="fee", message="Comision no numerica")
                    )
                    continue
                if shares is None or price is None or abs(shares) < _MIN_STORED_QUANTITY or price <= 0:
                    errors.append(
                        RowValidationError(
                            row_number=row_idx,
                            field="shares",
                            message="Cantidad o precio ausentes o no validos en una operacion con importe",
                        )
                    )
                    continue
                if (
                    abs(shares) > _MAX_NUMERIC_20_6
                    or price > _MAX_NUMERIC_20_6
                    or (fee is not None and abs(fee) > _MAX_NUMERIC_20_2)
                ):
                    errors.append(
                        RowValidationError(
                            row_number=row_idx,
                            field="shares",
                            message="Cantidad, precio o comision fuera de rango",
                        )
                    )
                    continue
                # Contraste de coste: |importe| debe cuadrar con cantidad x precio
                # (con o sin la comision). Si el extracto trae divisa original,
                # el importe en esa divisa decide en cual esta el precio. Sin
                # cuadre no se importa un coste sin contrastar.
                expected = abs(shares) * price
                fee_abs = abs(fee) if fee is not None else Decimal(0)
                original = number_or_none(get("original_amount"), mark)
                original_ccy = get("original_currency").upper()
                account_currency = currency
                fee_in_account_currency = False
                if amount_matches(expected, abs(amount), fee_abs):
                    diff = amount_mismatch(expected, abs(amount), fee_abs)
                    if material_mismatch(expected, diff):
                        warnings.append(mismatch_warning(row_idx, diff, currency))
                elif (
                    original is not None
                    and original_ccy
                    and original_ccy != currency
                    and amount_matches(expected, abs(original), Decimal(0))
                ):
                    try:
                        currency = normalize_currency_cell(original_ccy)
                        # La comision viene en la divisa de la cuenta, no en la
                        # del precio: va como fila ``fee`` aparte (sin convertir).
                        fee_in_account_currency = fee_abs != 0
                    except ValueError:
                        skipped.add(
                            "amount", "divisa original no reconocida: no se importa sin contrastar", row_idx
                        )
                        continue
                else:
                    skipped.add(
                        "amount",
                        f"{kind} cuyo importe no cuadra con cantidad x precio (ni en la divisa original): "
                        "no se importa un coste sin contrastar, revisala y anadela a mano",
                        row_idx,
                    )
                    continue
                if (number_or_none(get("tax"), mark) or Decimal(0)) != 0:
                    tax_on_trades = True
                items.append(
                    ParsedTransaction(
                        row_number=row_idx,
                        ticker=symbol,
                        date=day.isoformat(),
                        action=kind.lower(),
                        quantity=float(abs(shares)),
                        price=float(price),
                        fees=0.0 if fee_in_account_currency else float(fee_abs),
                        currency=currency,
                        name=get("name") or symbol,
                        external_ref=f"trade_republic:{tx_id}" if tx_id else None,
                    )
                )
                if fee_in_account_currency:
                    items.append(
                        ParsedTransaction(
                            row_number=row_idx,
                            ticker=symbol,
                            date=day.isoformat(),
                            action="fee",
                            quantity=1.0,
                            price=float(fee_abs),
                            fees=0.0,
                            currency=account_currency,
                            name=get("name") or symbol,
                            external_ref=f"trade_republic:{tx_id}" if tx_id else None,
                        )
                    )
            else:
                if amount < 0:
                    skipped.add("amount", "DIVIDEND negativo (reversion o ajuste)", row_idx)
                    continue
                if amount > _MAX_NUMERIC_20_6:
                    errors.append(
                        RowValidationError(
                            row_number=row_idx, field="amount", message="Importe fuera de rango"
                        )
                    )
                    continue
                if (number_or_none(get("tax"), mark) or Decimal(0)) != 0:
                    tax_on_dividends = True
                items.append(
                    ParsedTransaction(
                        row_number=row_idx,
                        ticker=symbol,
                        date=day.isoformat(),
                        action="dividend",
                        quantity=1.0,
                        price=float(amount),
                        fees=0.0,
                        currency=currency,
                        name=get("name") or symbol,
                        external_ref=f"trade_republic:{tx_id}" if tx_id else None,
                    )
                )

        warnings.extend(skipped.warnings())
        if tax_on_trades:
            warnings.append(
                RowValidationError(
                    row_number=0,
                    field="tax",
                    message="La columna tax de las operaciones no se importa (no es comision de compraventa)",
                )
            )
        if tax_on_dividends:
            warnings.append(
                RowValidationError(
                    row_number=0,
                    field="tax",
                    message="Hay dividendos con tax: se importa el importe recibido y NO se suma la retencion (el extracto no dice si es bruto o neto)",
                )
            )
        return TransactionImportPreviewResponse(
            success=not errors,
            total_rows=len(rows),
            valid_rows_count=len(items),
            invalid_rows_count=len({e.row_number for e in errors}),
            detected_columns={"broker": self.name},
            preview_items=items,
            errors=errors,
            warnings=warnings,
        )


PARSER = TradeRepublicParser()
