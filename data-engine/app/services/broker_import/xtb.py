"""XTB: hoja «CASH OPERATION HISTORY» del xlsx de xStation (mejor esfuerzo).

Verificado contra el convertidor abierto dickwolff/Export-To-Ghostfolio
(xtbConverter.ts) y su issue 190, NO contra un export real: los campos son
ID, Type, Time, Symbol, Comment, Amount. Como el orden en el xlsx no esta
confirmado, se lee por NOMBRE de cabecera (nunca por posicion) y la fila de
cabecera se localiza buscando ID + Type + Time + Comment + Amount (el libro
trae varias hojas y metadatos de cuenta encima).

- Compra/venta de acciones o ETF: la cantidad y el precio solo estan en el
  comentario («OPEN BUY 10/10 @ 123.45»); la direccion la da el TIPO. El importe
  es en la moneda de la CUENTA y el precio en la del valor. Si |importe|
  cuadra con cantidad x precio, entra tal cual. Si no cuadra pero el sufijo
  de mercado implica otra divisa que la de la cuenta (AAPL.US con cuenta
  EUR, el caso tipico) y el ratio importe/(cantidad x precio) es un FX
  plausible entre esas divisas, entra con precio DERIVADO del importe
  (|importe|/cantidad, en divisa de cuenta): la posicion y la caja cuadran
  con el extracto y el precio original con su FX implicito quedan en la
  nota y en un aviso. Si ni eso (misma divisa y no cuadra, o ratio
  implausible), se avisa y no se importa un coste sin contrastar.
- Dividendo: cantidad 1 e importe recibido (en moneda de la cuenta), como DEGIRO;
  la retencion («Withholding Tax» / «WHT») entra como retencion.
- Todo lo demas (depositos, intereses, comisiones, swaps, spin-off, cierres de
  posicion...) es AVISO agrupado por tipo; nada se descarta en silencio.
- La moneda de la cuenta no esta en las filas: se lee de los metadatos sobre la
  cabecera («Currency» / «Divisa» / «Moneda»); sin ella nada se importa y se avisa.
"""

from __future__ import annotations

import datetime as dt
import io
import re
from decimal import Decimal, InvalidOperation

from app.services.broker_import.common import (
    SkipLedger,
    amount_matches,
    amount_mismatch,
    material_mismatch,
    mismatch_warning,
)
from app.services.transaction_import_service import (
    _MAX_NUMERIC_20_6,
    _MIN_STORED_QUANTITY,
    MAX_IMPORT_ROWS,
    ParsedTransaction,
    RowValidationError,
    TransactionImportPreviewResponse,
    normalize_currency_cell,
)

_REQUIRED = ("id", "type", "time", "comment", "amount")
_HEADER_SCAN_ROWS = 40
_COMMENT_TRADE = re.compile(
    r"(?:OPEN|CLOSE)\s+(?:BUY|SELL)\s+(?P<qty>\d+(?:\.\d+)?)(?:\s*/\s*\d+(?:\.\d+)?)?\s*@\s*(?P<price>\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
_DATE_DMY = re.compile(r"^(\d{1,2})[./](\d{1,2})[./](\d{4})(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?$")
_DATE_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:[ T]\d{1,2}:\d{2}(?::\d{2})?)?$")
_CURRENCY_LABELS = ("currency", "divisa", "moneda")
# Sufijo de mercado de XTB -> sufijo Yahoo ("" = sin sufijo). Cualquier otro se avisa.
_SUFFIXES = {
    "US": "",
    "UK": ".L",
    "DE": ".DE",
    "ES": ".MC",
    "FR": ".PA",
    "NL": ".AS",
    "IT": ".MI",
    "PL": ".WA",
}
# Divisa de cotizacion que implica cada sufijo de mercado de XTB.
_SUFFIX_CURRENCY = {
    "US": "USD",
    "UK": "GBP",
    "DE": "EUR",
    "ES": "EUR",
    "FR": "EUR",
    "NL": "EUR",
    "IT": "EUR",
    "PL": "PLN",
}
# FX plausible entre EUR/USD/GBP/PLN (el peor par, USD/PLN, ronda 4; el
# inverso 0,25): fuera de [0,1, 10] no es un tipo de cambio, es un dato roto.
_FX_RATIO_MIN = Decimal("0.1")
_FX_RATIO_MAX = Decimal("10")


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _find_header(rows: list[list[object]]) -> tuple[int, dict[str, int]] | None:
    for n, row in enumerate(rows[:_HEADER_SCAN_ROWS]):
        index: dict[str, int] = {}
        for i, cell in enumerate(row):
            index.setdefault(_text(cell).lower(), i)
        if all(k in index for k in _REQUIRED):
            return n, index
    return None


def _account_currency(rows_above: list[list[object]]) -> str | None:
    for row in rows_above:
        cells = [_text(c) for c in row]
        for i, cell in enumerate(cells[:-1]):
            if cell.lower().rstrip(":") in _CURRENCY_LABELS:
                for nxt in cells[i + 1 :]:
                    if nxt:
                        try:
                            return normalize_currency_cell(nxt)
                        except ValueError:
                            break
    return None


def _day(value: object) -> str | None:
    if isinstance(value, dt.datetime):
        return value.date().isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    raw = _text(value)
    try:
        if m := _DATE_ISO.match(raw):
            return dt.date(int(m[1]), int(m[2]), int(m[3])).isoformat()
        if m := _DATE_DMY.match(raw):
            return dt.date(int(m[3]), int(m[2]), int(m[1])).isoformat()
    except ValueError:
        return None
    return None


def _number(value: object) -> Decimal | None:
    if isinstance(value, int | float):
        try:
            return Decimal(str(value))
        except InvalidOperation:  # pragma: no cover - float finito siempre convierte
            return None
    raw = _text(value).replace(" ", "")
    if not raw:
        return None
    if "," in raw and "." in raw:
        raw = (
            raw.replace(",", "")
            if raw.rfind(".") > raw.rfind(",")
            else raw.replace(".", "").replace(",", ".")
        )
    elif "," in raw:
        raw = raw.replace(",", ".")
    try:
        return Decimal(raw)
    except InvalidOperation:
        return None


def _ticker(symbol: str) -> str | None:
    base, _, suffix = symbol.strip().upper().rpartition(".")
    if not base:
        return None
    if suffix not in _SUFFIXES:
        return None
    return base + _SUFFIXES[suffix]


def _classify(kind: str, comment: str) -> str:
    k, c = kind.lower(), comment.lower()
    if "withholding" in k or c.startswith("wht"):
        return "withholding"
    if "spin" in k:
        return "other"  # el spin-off es una operacion corporativa, aunque XTB la llame dividendo
    if "dividend" in k or "divident" in k:
        return "dividend"
    if "purchase" in k or "compra" in k:
        return "buy"
    if "sale" in k or "venta" in k or "vende" in k:
        return "sell"
    return "other"


def parse_xtb_sheet(rows: list[list[object]]) -> TransactionImportPreviewResponse | None:
    """Respuesta de importacion si la hoja es la de operaciones de efectivo de XTB; si no, None."""
    found = _find_header(rows)
    if found is None:
        return None
    header_at, index = found
    currency = _account_currency(rows[:header_at])
    data = [(n, r) for n, r in enumerate(rows, start=1) if n > header_at + 1 and any(_text(c) for c in r)]
    if len(data) > MAX_IMPORT_ROWS:
        raise ValueError(f"El archivo supera el maximo de {MAX_IMPORT_ROWS} filas; dividelo en varios lotes")

    def cell(row: list[object], key: str) -> object:
        i = index.get(key, -1)
        return row[i] if 0 <= i < len(row) else None

    items: list[ParsedTransaction] = []
    errors: list[RowValidationError] = []
    warnings: list[RowValidationError] = []
    skipped = SkipLedger()
    seen: dict[str, int] = {}
    symbol_ix = "symbol" in index

    for row_no, row in data:
        kind, comment = _text(cell(row, "type")), _text(cell(row, "comment"))
        row_id = _text(cell(row, "id"))
        if row_id:
            if row_id in seen:
                warnings.append(
                    RowValidationError(
                        row_number=row_no,
                        field="id",
                        message=f"Fila duplicada: mismo ID que la fila {seen[row_id]}; se omite",
                    )
                )
                continue
            seen[row_id] = row_no
        action = _classify(kind, comment)
        if action == "other":
            skipped.add(
                "type",
                f"operacion de efectivo ({kind or 'sin tipo'}), no es una operacion de cartera",
                row_no,
            )
            continue
        day = _day(cell(row, "time"))
        if day is None:
            errors.append(
                RowValidationError(
                    row_number=row_no,
                    field="date",
                    message="Fecha ausente o no valida",
                    raw_value=_text(cell(row, "time")) or None,
                )
            )
            continue
        amount = _number(cell(row, "amount"))
        if amount is None or amount == 0:
            errors.append(
                RowValidationError(
                    row_number=row_no, field="amount", message="Importe ausente, cero o no numerico"
                )
            )
            continue
        if abs(amount) > _MAX_NUMERIC_20_6:
            errors.append(
                RowValidationError(row_number=row_no, field="amount", message="Importe fuera de rango")
            )
            continue
        symbol = _text(cell(row, "symbol")) if symbol_ix else ""
        ticker = _ticker(symbol)
        if ticker is None:
            skipped.add(
                "symbol",
                "simbolo ausente o con sufijo de mercado no reconocido (acepta .US .UK .DE .ES .FR .NL .IT .PL): anadela a mano",
                row_no,
            )
            continue
        if currency is None:
            skipped.add(
                "currency",
                "no se encontro la moneda de la cuenta en los metadatos de la hoja: no se asume ninguna",
                row_no,
            )
            continue
        if action in ("dividend", "withholding"):
            if action == "dividend" and amount < 0:
                skipped.add("amount", "dividendo negativo (comision o reversion)", row_no)
                continue
            if action == "withholding" and amount > 0:
                skipped.add("amount", "devolucion de retencion (importe positivo)", row_no)
                continue
            items.append(
                ParsedTransaction(
                    row_number=row_no,
                    ticker=ticker,
                    date=day,
                    action=action,
                    quantity=1.0,
                    price=float(abs(amount)),
                    fees=0.0,
                    currency=currency,
                    external_ref=f"xtb:{row_id}" if row_id else None,
                )
            )
            continue
        match = _COMMENT_TRADE.search(comment)
        if match is None:
            skipped.add(
                "comment",
                "comentario de la operacion sin cantidad y precio reconocibles: anadela a mano",
                row_no,
            )
            continue
        shares, price = Decimal(match["qty"]), Decimal(match["price"])
        if (
            shares < _MIN_STORED_QUANTITY
            or price <= 0
            or shares > _MAX_NUMERIC_20_6
            or price > _MAX_NUMERIC_20_6
        ):
            errors.append(
                RowValidationError(
                    row_number=row_no, field="quantity", message="Titulos o precio fuera de rango"
                )
            )
            continue
        if (action == "buy") != (amount < 0):
            skipped.add("amount", "signo del importe contrario al tipo de operacion: no se importa", row_no)
            continue
        notes = None
        if not amount_matches(shares * price, abs(amount), Decimal(0)):
            suffix = symbol.strip().upper().rpartition(".")[2]
            implied = _SUFFIX_CURRENCY.get(suffix)
            ratio = abs(amount) / (shares * price)
            if (
                implied is None
                or implied == currency
                or not (_FX_RATIO_MIN <= ratio <= _FX_RATIO_MAX)
            ):
                skipped.add(
                    "amount",
                    "importe que no cuadra con cantidad x precio y no se explica por la divisa del valor: no se importa un coste sin contrastar, anadela a mano",
                    row_no,
                )
                continue
            # Valor en otra divisa que la cuenta: el importe en divisa de
            # cuenta ES el coste contrastado; el precio derivado lo reparte
            # por titulo. El precio del comentario y el FX implicito quedan
            # en la nota para poder auditar la conversion.
            derived = abs(amount) / shares
            notes = (
                f"Precio derivado del importe en {currency} "
                f"(extracto: {price} {implied}, FX implicito {ratio:.6f} "
                f"{currency}/{implied})"
            )
            warnings.append(
                RowValidationError(
                    row_number=row_no,
                    field="amount",
                    message=(
                        f"Valor en {implied} con cuenta en {currency}: se importa "
                        f"con precio derivado del importe ({derived:.6f} {currency} "
                        f"por titulo, FX implicito {ratio:.6f})"
                    ),
                )
            )
            price = derived
        else:
            diff = amount_mismatch(shares * price, abs(amount), Decimal(0))
            if material_mismatch(shares * price, diff):
                warnings.append(mismatch_warning(row_no, diff, currency))
        items.append(
            ParsedTransaction(
                row_number=row_no,
                ticker=ticker,
                date=day,
                action=action,
                quantity=float(shares),
                price=float(price),
                fees=0.0,
                currency=currency,
                notes=notes,
                external_ref=f"xtb:{row_id}" if row_id else None,
            )
        )

    warnings.extend(skipped.warnings())
    return TransactionImportPreviewResponse(
        success=not errors,
        total_rows=len(data),
        valid_rows_count=len(items),
        invalid_rows_count=len({e.row_number for e in errors}),
        detected_columns={"broker": "xtb_cash_operations"},
        preview_items=items,
        errors=errors,
        warnings=warnings,
    )


def preview_xtb_workbook(file_bytes: bytes) -> TransactionImportPreviewResponse | None:
    """Abre el xlsx y busca en todas las hojas la de operaciones de efectivo de XTB (None si no hay)."""
    from app.services.document_ingestion_service import guard_ooxml_zip, guard_xlsx_dimensions  # noqa: PLC0415

    guard_ooxml_zip(file_bytes)
    # Misma guarda anti hoja dispersa que la ingesta: este lector recorre
    # TODAS las hojas enteras antes de decidir si es XTB.
    guard_xlsx_dimensions(file_bytes)
    try:
        import openpyxl  # noqa: PLC0415

        wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True, read_only=True)
        sheets = [[list(r) for r in ws.iter_rows(values_only=True)] for ws in wb.worksheets]
    except Exception:
        return None  # lo reporta el lector generico con su mensaje
    matches = [result for rows in sheets if (result := parse_xtb_sheet(rows)) is not None]
    if not matches:
        return None
    first = matches[0]
    if len(matches) > 1:
        first.warnings.append(
            RowValidationError(
                row_number=0,
                field="sheet",
                message=f"{len(matches) - 1} hoja(s) mas parecen operaciones de efectivo de XTB: solo se importa la primera, importa las demas por separado",
            )
        )
    return first
