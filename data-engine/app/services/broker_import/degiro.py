"""DEGIRO: informes «Transacciones» (19 columnas) y «Estado de cuenta» (12).

Formatos verificados contra un export real publico de 2022
(autodeclaro.es/.../Transactions_DeGiro.csv) y el convertidor abierto
Export-To-Ghostfolio (degiroConverter.ts); DEGIRO no publica el esquema. Las
cabeceras cambian con el idioma de la cuenta y varias columnas de importe/
moneda NO tienen nombre, asi que se lee por POSICION y se detecta por la
estructura: ISIN en la columna 4 (Transacciones, >=19 columnas) o en la 5
(Estado de cuenta, 12 columnas) mas la columna Producto justo antes.

Transacciones (posiciones 0-based): 0 fecha dd-mm-aaaa, 2 producto, 3 ISIN,
6 numero (negativo = venta), 7 precio y 8 su divisa, 14 costes y 15 su divisa,
16 total y 17 su divisa, 18 ID Orden. Una orden puede ejecutarse en varias
filas con el MISMO ID Orden, asi que solo se descartan filas identicas enteras.
Los costes llevan la divisa de la cuenta: si no es la del precio van como fila
``fee`` aparte (no se convierten ni se inventan).

Estado de cuenta (para lo que Transacciones no trae): solo dividendos y su
retencion. Las compraventas de este informe se avisan para no duplicarlas con
Transacciones. Posiciones: 0 fecha, 3 producto, 4 ISIN, 5 descripcion, 7 divisa,
8 importe. La descripcion va en el idioma de la cuenta: la clasificacion es por
palabras clave tolerantes y lo no reconocido se avisa.
"""

from __future__ import annotations

import re
import unicodedata
from decimal import Decimal

from app.services.broker_import.common import (
    SkipLedger,
    amount_matches,
    amount_mismatch,
    file_decimal_mark,
    material_mismatch,
    mismatch_warning,
    number_or_none,
)
from app.services.transaction_import_service import (
    _ISIN_RE,
    _MAX_NUMERIC_20_2,
    _MAX_NUMERIC_20_6,
    _MIN_STORED_QUANTITY,
    ImportReconciliation,
    ImportStatementCash,
    ParsedTransaction,
    RowValidationError,
    TransactionImportPreviewResponse,
    normalize_currency_cell,
    parse_flexible_date,
)

_PRODUCT_NAMES = {"producto", "product", "produkt", "produit", "prodotto"}
_TX_MIN_COLUMNS = 19
_ACC_COLUMNS = 12

_NOISE_WORDS = (
    "ideal",
    "flatex",
    "cash sweep",
    "sweep",
    "withdrawal",
    "pass through",
    "passthrough",
    "productwijziging",
    "wahrungswechsel",
    "waehrungswechsel",
    "retirada",
    "ingreso",
    "deposit",
    "reserva",
    "courtesy",
    "cortesia",
    "interest",
    "interes",
    "comision",
    "fee",
    "kosten",
    "gebuhr",
    "frais",
    "cambio de divisa",
    "fx ",
    "valuta",
    "currency",
)
_TAX_WORDS = ("tax", "impuesto", "belasting", "steuer", "impot", "retencion", "withholding")
_STOCK_DIVIDEND = (
    "stock dividend",
    "dividendo en acciones",
    "dividend en acciones",
    "dividend in shares",
    "aandelendividend",
)
_TRADE_RE = re.compile(
    r"^(compra|venta|buy|sell|koop|verkoop|kauf|verkauf|achat|vente)\s+\d.*@", re.IGNORECASE
)


def _norm(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", plain.lower().replace("-", " ").replace("_", " ")).strip()


def _cell(row: list[str], i: int) -> str:
    return row[i].strip() if 0 <= i < len(row) else ""


def _response(rows, items, errors, warnings, name) -> TransactionImportPreviewResponse:
    return TransactionImportPreviewResponse(
        success=not errors,
        total_rows=len(rows),
        valid_rows_count=len(items),
        invalid_rows_count=len({e.row_number for e in errors}),
        detected_columns={"broker": name},
        preview_items=items,
        errors=errors,
        warnings=warnings,
    )


class DegiroTransactionsParser:
    name = "degiro_transactions"

    def matches(self, headers: list[str]) -> bool:
        return (
            len(headers) >= _TX_MIN_COLUMNS
            and _norm(headers[3]) == "isin"
            and _norm(headers[2]) in _PRODUCT_NAMES
        )

    def parse(self, headers: list[str], rows: list[list[str]]) -> TransactionImportPreviewResponse:
        mark = file_decimal_mark(rows, [6, 7, 14])
        items: list[ParsedTransaction] = []
        errors: list[RowValidationError] = []
        warnings: list[RowValidationError] = []
        skipped = SkipLedger()
        seen: dict[tuple, int] = {}

        for row_idx, row in enumerate(rows, start=2):
            isin = _cell(row, 3).upper()
            key = tuple(c.strip() for c in row)
            if key in seen:
                warnings.append(
                    RowValidationError(
                        row_number=row_idx,
                        field="row",
                        message=f"Fila duplicada: identica a la fila {seen[key]}; se omite",
                    )
                )
                continue
            seen[key] = row_idx

            if not _ISIN_RE.fullmatch(isin):
                errors.append(
                    RowValidationError(
                        row_number=row_idx,
                        field="isin",
                        message="ISIN ausente o no valido",
                        raw_value=isin or None,
                    )
                )
                continue
            try:
                day = parse_flexible_date(_cell(row, 0), month_first=False)
            except ValueError as exc:
                errors.append(
                    RowValidationError(
                        row_number=row_idx, field="date", message=str(exc), raw_value=_cell(row, 0) or None
                    )
                )
                continue
            qty, price = number_or_none(_cell(row, 6), mark), number_or_none(_cell(row, 7), mark)
            if qty is None or price is None or qty == 0:
                errors.append(
                    RowValidationError(
                        row_number=row_idx,
                        field="quantity",
                        message="Numero o precio ausentes o no numericos",
                    )
                )
                continue
            if price == 0:
                skipped.add(
                    "price",
                    "fila con precio 0 (derechos, NON TRADEABLE o regalo): no se inventa el coste, anadela a mano si procede",
                    row_idx,
                )
                continue
            if (
                price < 0
                or abs(qty) < _MIN_STORED_QUANTITY
                or abs(qty) > _MAX_NUMERIC_20_6
                or price > _MAX_NUMERIC_20_6
            ):
                errors.append(
                    RowValidationError(
                        row_number=row_idx, field="quantity", message="Cantidad o precio fuera de rango"
                    )
                )
                continue
            try:
                currency = normalize_currency_cell(_cell(row, 8))
            except ValueError as exc:
                errors.append(
                    RowValidationError(
                        row_number=row_idx,
                        field="currency",
                        message=str(exc),
                        raw_value=_cell(row, 8) or None,
                    )
                )
                continue

            # Contraste de coste: Valor local (col. 10) debe cuadrar con
            # |numero| x precio. Sin cuadre o sin Valor local no se importa un
            # coste sin contrastar.
            local_value = number_or_none(_cell(row, 9), mark)
            if local_value is None or not amount_matches(abs(qty) * price, abs(local_value), Decimal(0)):
                skipped.add(
                    "price",
                    "Valor local ausente o que no cuadra con numero x precio: "
                    "no se importa un coste sin contrastar, revisala y anadela a mano",
                    row_idx,
                )
                continue
            diff = amount_mismatch(abs(qty) * price, abs(local_value), Decimal(0))
            if material_mismatch(abs(qty) * price, diff):
                warnings.append(mismatch_warning(row_idx, diff, currency))
            fee_raw = number_or_none(_cell(row, 14), mark)
            if fee_raw is None and _cell(row, 14):
                errors.append(
                    RowValidationError(row_number=row_idx, field="fees", message="Costes no numericos")
                )
                continue
            fee = abs(fee_raw) if fee_raw is not None else Decimal(0)
            if fee > _MAX_NUMERIC_20_2:
                errors.append(
                    RowValidationError(row_number=row_idx, field="fees", message="Costes fuera de rango")
                )
                continue
            fee_in_row, fee_row_currency = fee, None
            if fee != 0:
                fee_ccy_raw = _cell(row, 15) or _cell(row, 17)
                try:
                    fee_currency = normalize_currency_cell(fee_ccy_raw) if fee_ccy_raw else None
                except ValueError:
                    fee_currency = None
                if fee_currency is None:
                    fee_in_row = Decimal(0)
                    warnings.append(
                        RowValidationError(
                            row_number=row_idx,
                            field="fees",
                            message="Costes sin divisa en el extracto: no se importan (anadelos a mano)",
                        )
                    )
                elif fee_currency != currency:
                    fee_in_row, fee_row_currency = Decimal(0), fee_currency

            items.append(
                ParsedTransaction(
                    row_number=row_idx,
                    ticker=isin,
                    date=day.isoformat(),
                    action="buy" if qty > 0 else "sell",
                    quantity=float(abs(qty)),
                    price=float(price),
                    fees=float(fee_in_row),
                    currency=currency,
                    name=_cell(row, 2) or isin,
                    external_ref=f"degiro:{_cell(row, 18)}" if _cell(row, 18) else None,
                )
            )
            if fee_row_currency is not None:
                items.append(
                    ParsedTransaction(
                        row_number=row_idx,
                        ticker=isin,
                        date=day.isoformat(),
                        action="fee",
                        quantity=1.0,
                        price=float(fee),
                        fees=0.0,
                        currency=fee_row_currency,
                        name=_cell(row, 2) or isin,
                        external_ref=f"degiro:{_cell(row, 18)}" if _cell(row, 18) else None,
                    )
                )

        warnings.extend(skipped.warnings())
        return _response(rows, items, errors, warnings, self.name)


class DegiroAccountParser:
    name = "degiro_account"

    def matches(self, headers: list[str]) -> bool:
        return (
            len(headers) == _ACC_COLUMNS
            and _norm(headers[4]) == "isin"
            and _norm(headers[3]) in _PRODUCT_NAMES
        )

    def parse(self, headers: list[str], rows: list[list[str]]) -> TransactionImportPreviewResponse:
        mark = file_decimal_mark(rows, [8, 10])
        items: list[ParsedTransaction] = []
        errors: list[RowValidationError] = []
        skipped = SkipLedger()
        # Columna Saldo (9 divisa, 10 importe): ancla de caja del extracto.
        # Gana la fila de fecha mas reciente (a igual fecha, la ultima del
        # fichero: el orden intradia del export es el de ejecucion).
        saldo: tuple[str, int, ImportStatementCash] | None = None

        for row_idx, row in enumerate(rows, start=2):
            saldo_amount = number_or_none(_cell(row, 10), mark)
            if saldo_amount is not None and _cell(row, 9):
                try:
                    saldo_day = parse_flexible_date(_cell(row, 0), month_first=False).isoformat()
                    saldo_ccy = normalize_currency_cell(_cell(row, 9))
                except ValueError:
                    saldo_day = None
                if saldo_day is not None and (
                    saldo is None or (saldo_day, row_idx) >= (saldo[0], saldo[1])
                ):
                    saldo = (
                        saldo_day,
                        row_idx,
                        ImportStatementCash(
                            currency=saldo_ccy,
                            amount=float(saldo_amount),
                            as_of=saldo_day,
                            source="degiro_account_saldo",
                        ),
                    )
            desc = _norm(_cell(row, 5))
            if _TRADE_RE.match(_cell(row, 5)):
                skipped.add(
                    "description",
                    "compraventa del Estado de cuenta: se importa desde el informe Transacciones (con precio y cantidad exactos)",
                    row_idx,
                )
                continue
            is_dividend = "dividend" in desc
            if not is_dividend:
                noisy = any(w in desc for w in _NOISE_WORDS)
                label = "movimiento de efectivo o comision" if noisy else "descripcion no reconocida"
                skipped.add("description", f"{label}: no es un dividendo", row_idx)
                continue
            if any(w in desc for w in _STOCK_DIVIDEND):
                skipped.add(
                    "description",
                    "dividendo en acciones (operacion corporativa): revisa tu posicion a mano",
                    row_idx,
                )
                continue
            is_tax = any(w in desc for w in _TAX_WORDS)
            isin = _cell(row, 4).upper()
            if not _ISIN_RE.fullmatch(isin):
                errors.append(
                    RowValidationError(
                        row_number=row_idx,
                        field="isin",
                        message="ISIN ausente o no valido",
                        raw_value=isin or None,
                    )
                )
                continue
            try:
                day = parse_flexible_date(_cell(row, 0), month_first=False)
            except ValueError as exc:
                errors.append(
                    RowValidationError(
                        row_number=row_idx, field="date", message=str(exc), raw_value=_cell(row, 0) or None
                    )
                )
                continue
            amount = number_or_none(_cell(row, 8), mark)
            if amount is None and _cell(row, 8):
                errors.append(
                    RowValidationError(row_number=row_idx, field="amount", message="Importe no numerico")
                )
                continue
            if amount is None or amount == 0:
                skipped.add("amount", "dividendo sin importe", row_idx)
                continue
            if abs(amount) > _MAX_NUMERIC_20_6:
                errors.append(
                    RowValidationError(row_number=row_idx, field="amount", message="Importe fuera de rango")
                )
                continue
            try:
                currency = normalize_currency_cell(_cell(row, 7))
            except ValueError as exc:
                errors.append(
                    RowValidationError(
                        row_number=row_idx,
                        field="currency",
                        message=str(exc),
                        raw_value=_cell(row, 7) or None,
                    )
                )
                continue
            if is_tax and amount > 0:
                skipped.add("amount", "devolucion de retencion de dividendo (importe positivo)", row_idx)
                continue
            if not is_tax and amount < 0:
                skipped.add("amount", "dividendo negativo (reversion)", row_idx)
                continue
            items.append(
                ParsedTransaction(
                    row_number=row_idx,
                    ticker=isin,
                    date=day.isoformat(),
                    action="withholding" if is_tax else "dividend",
                    quantity=1.0,
                    price=float(abs(amount)),
                    fees=0.0,
                    currency=currency,
                    name=_cell(row, 3) or isin,
                    external_ref=f"degiro:{_cell(row, 11)}" if _cell(row, 11) else None,
                )
            )

        response = _response(rows, items, errors, skipped.warnings(), self.name)
        if saldo is not None:
            response.reconciliation = ImportReconciliation(statement_cash=[saldo[2]])
        return response


TRANSACTIONS_PARSER = DegiroTransactionsParser()
ACCOUNT_PARSER = DegiroAccountParser()
