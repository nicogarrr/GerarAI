"""MyInvestor / Inversis: «Operaciones» de fondos y «Movimientos» de cuenta.

Formatos verificados contra los fixtures anonimizados del addon abierto
blastik/myinvestor-importer-addon (src/__fixtures__/sample-fondos.xls y
sample-movimientos.xls). Ambos son tablas HTML con extension .xls (ISO-8859-1).

Operaciones de fondos (11 columnas tras expandir colspan; posicion): 0 fecha
operacion (AAAA-MM-DD), 2 n. de operacion, 4 tipo, 5 ISIN, 6 valor, 7 titulos,
8 divisa, 9 precio neto, 10 importe neto. Es el export que trae ISIN, cantidad
y precio, asi que es el UNICO que importa operaciones. Suscripciones, altas y
traspasos de entrada son compras; reembolsos, bajas y traspasos de salida,
ventas. Un traspaso entra como compra/venta al precio de la operacion (el
coste fiscal de origen NO se traslada: se avisa). Dedupe por n. de operacion;
dos operaciones identicas con distinto numero son dos.

Movimientos de cuenta (7 columnas): el concepto de las compraventas de
acciones/renta fija y de los dividendos lleva el NOMBRE del valor y los
titulos («NOMBRE @ 20») pero NO el ISIN, asi que no se pueden asignar a un
valor sin inventarlo: cada una se avisa fila a fila con sus datos para
anadirla a mano, y el resto (intereses, comisiones, transferencias, bizum,
fondos) se avisa agrupado. Este export no importa filas.
"""

from __future__ import annotations

import re
import unicodedata
from decimal import Decimal, InvalidOperation

from app.services.broker_import.common import (
    SkipLedger,
    amount_matches,
    amount_mismatch,
    material_mismatch,
    mismatch_warning,
)
from app.services.broker_import.html_table import Cell
from app.services.transaction_import_service import (
    _ISIN_RE,
    _MAX_NUMERIC_20_6,
    _MIN_STORED_QUANTITY,
    ImportReconciliation,
    ImportStatementCash,
    ParsedTransaction,
    RowValidationError,
    TransactionImportPreviewResponse,
    normalize_currency_cell,
)

_ISO_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_ES_DATE = re.compile(r"^(\d{2})/(\d{2})/(\d{4})$")
_SHARES_RE = re.compile(r"^(?P<anul>ANUL\.?\s+)?(?P<name>.+?)\s*@\s*(?P<qty>[\d.,]+)\s*$", re.IGNORECASE)


def _norm(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", plain.lower()).strip()


def _dec(raw: str) -> Decimal | None:
    try:
        return Decimal(raw.strip())
    except (InvalidOperation, AttributeError):
        return None


def _es_number(raw: str) -> Decimal | None:
    """Numero es-ES del export de Movimientos: «-2.642,00», «+0,84», «100.000,00»."""
    token = raw.strip().replace("+", "")
    if not re.fullmatch(r"-?\d{1,3}(\.\d{3})*(,\d+)?|-?\d+(,\d+)?", token):
        return None
    return _dec(token.replace(".", "").replace(",", "."))


def _iso_date(raw: str) -> str | None:
    text = raw.strip()
    m = _ISO_DATE.match(text)
    if m:
        y, mo, d = (int(g) for g in m.groups())
    else:
        m = _ES_DATE.match(text)
        if not m:
            return None
        d, mo, y = (int(g) for g in m.groups())
    try:
        from datetime import date

        return date(y, mo, d).isoformat()
    except ValueError:
        return None


def _cell_text(row: list[Cell], i: int) -> str:
    return row[i].text.strip() if i < len(row) else ""


def _has_substance(row: list[Cell]) -> bool:
    """Fila con algo que perder: tipo, ISIN, fecha valida o algun dato de titulos/precio/importe."""
    return bool(
        _cell_text(row, 4)
        or _cell_text(row, 5)
        or _iso_date(_cell_text(row, 0))
        or any(_cell_text(row, i) for i in (7, 9, 10))
    )


def _headers_of(rows: list[list[Cell]], needle: str) -> int | None:
    for i, row in enumerate(rows[:6]):
        if any(needle in _norm(c.text) for c in row):
            return i
    return None


def _response(total, items, errors, warnings, name) -> TransactionImportPreviewResponse:
    return TransactionImportPreviewResponse(
        success=not errors,
        total_rows=total,
        valid_rows_count=len(items),
        invalid_rows_count=len({e.row_number for e in errors}),
        detected_columns={"broker": name},
        preview_items=items,
        errors=errors,
        warnings=warnings,
    )


class MyInvestorFundsParser:
    name = "myinvestor_fondos"

    def matches_table(self, rows: list[list[Cell]]) -> bool:
        i = _headers_of(rows, "isin")
        if i is None:
            return False
        head = [_norm(c.text) for c in rows[i]]
        return len(head) >= 11 and head[5] == "isin" and "titulos" in head[7] and "precio" in head[9]

    def parse_table(self, rows: list[list[Cell]]) -> TransactionImportPreviewResponse:
        header_at = _headers_of(rows, "isin") or 0
        data = [
            (n, r) for n, r in enumerate(rows, start=1) if n > header_at + 1 and _has_substance(r)
        ]  # solo callan subcabeceras y totales: sin tipo, ISIN, fecha valida ni importes
        items: list[ParsedTransaction] = []
        errors: list[RowValidationError] = []
        warnings: list[RowValidationError] = []
        skipped = SkipLedger()
        seen: dict[str, int] = {}
        switch_rows = 0

        for row_no, row in data:
            if len(row) < 11:
                errors.append(
                    RowValidationError(
                        row_number=row_no,
                        field="row",
                        message=f"Fila con {len(row)} columnas tras expandir celdas combinadas (se esperan 11): no se importa",
                    )
                )
                continue
            if not _iso_date(row[0].text):
                errors.append(
                    RowValidationError(
                        row_number=row_no,
                        field="date",
                        message="Fecha de operacion ausente o no valida",
                        raw_value=row[0].text or None,
                    )
                )
                continue
            op_id = row[2].text.strip()
            if op_id:
                if op_id in seen:
                    warnings.append(
                        RowValidationError(
                            row_number=row_no,
                            field="operation_id",
                            message=f"Fila duplicada: mismo numero de operacion que la fila {seen[op_id]}; se omite",
                        )
                    )
                    continue
                seen[op_id] = row_no
            kind = _norm(row[4].text)
            if kind.startswith(("suscr", "alta")):
                action = "buy"
            elif kind.startswith(("reemb", "baja")):
                action = "sell"
            else:
                skipped.add(
                    "type",
                    f"tipo de operacion no soportado ({row[4].text or 'vacio'}): anadela a mano",
                    row_no,
                )
                continue
            isin = row[5].text.strip().upper()
            if not _ISIN_RE.fullmatch(isin):
                errors.append(
                    RowValidationError(
                        row_number=row_no,
                        field="isin",
                        message="ISIN ausente o no valido",
                        raw_value=isin or None,
                    )
                )
                continue
            day = _iso_date(row[0].text)
            shares, price, amount = _dec(row[7].value), _dec(row[9].value), _dec(row[10].value)
            if shares is None or price is None or amount is None:
                errors.append(
                    RowValidationError(
                        row_number=row_no,
                        field="quantity",
                        message="Titulos, precio o importe ausentes o no numericos",
                    )
                )
                continue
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
            try:
                currency = normalize_currency_cell(row[8].text)
            except ValueError as exc:
                errors.append(
                    RowValidationError(
                        row_number=row_no, field="currency", message=str(exc), raw_value=row[8].text or None
                    )
                )
                continue
            if not amount_matches(shares * price, abs(amount), Decimal(0)):
                skipped.add(
                    "amount",
                    "importe que no cuadra con titulos x precio: no se importa un coste sin contrastar, revisala y anadela a mano",
                    row_no,
                )
                continue
            diff = amount_mismatch(shares * price, abs(amount), Decimal(0))
            if material_mismatch(shares * price, diff):
                warnings.append(mismatch_warning(row_no, diff, currency))
            if "traspaso" in kind or "switch" in kind:
                switch_rows += 1
            items.append(
                ParsedTransaction(
                    row_number=row_no,
                    ticker=isin,
                    date=day,
                    action=action,
                    quantity=float(shares),
                    price=float(price),
                    fees=0.0,
                    currency=currency,
                    name=_cell_text(row, 6) or isin,
                    external_ref=f"myinvestor:{op_id}" if op_id else None,
                )
            )

        warnings.extend(skipped.warnings())
        if switch_rows:
            warnings.append(
                RowValidationError(
                    row_number=0,
                    field="type",
                    message=f"{switch_rows} traspaso(s)/switch entran como compra o venta al precio de la operacion: el coste fiscal de origen NO se traslada, revisalo",
                )
            )
        return _response(len(data), items, errors, warnings, self.name)


class MyInvestorMovementsParser:
    name = "myinvestor_movimientos"

    def matches_table(self, rows: list[list[Cell]]) -> bool:
        i = _headers_of(rows, "tipo de operacion")
        if i is None:
            return False
        head = [_norm(c.text) for c in rows[i]]
        return len(head) >= 7 and "concepto" in head and any(h.startswith("saldo") for h in head)

    def parse_table(self, rows: list[list[Cell]]) -> TransactionImportPreviewResponse:
        header_at = _headers_of(rows, "tipo de operacion") or 0
        data = [
            (n, r)
            for n, r in enumerate(rows, start=1)
            if n > header_at + 1 and not (len(r) > 1 and _norm(r[1].text).startswith("saldo"))
        ]  # «Saldo Inicio» / «Saldo Final» no son movimientos
        warnings: list[RowValidationError] = []
        skipped = SkipLedger()
        for row_no, row in data:
            if len(row) < 7:
                skipped.add(
                    "row",
                    f"fila con {len(row)} columnas tras expandir celdas combinadas (se esperan 7), no se puede leer",
                    row_no,
                )
                continue
            kind, concept = row[2].text.strip(), row[3].text.strip()
            amount = _es_number(row[5].text)
            nkind = _norm(kind)
            is_trade = nkind.startswith(("compra rv", "venta de valores", "compra rf", "amortizacion rf"))
            is_dividend = "dividendo" in nkind
            m = _SHARES_RE.match(concept) if (is_trade or is_dividend) else None
            if m:
                titles = _es_number(m.group("qty"))
                total = f"{abs(amount):.2f}" if amount is not None else "?"
                reversal = " (anulacion)" if m.group("anul") else ""
                warnings.append(
                    RowValidationError(
                        row_number=row_no,
                        field="type",
                        message=(
                            f"Omitida: {kind}{reversal} de {m.group('name').strip()}, {titles if titles is not None else '?'} titulos, "
                            f"importe {total} EUR el {row[0].text}. Este export no trae el ISIN: no se asigna a un valor "
                            "sin inventarlo, anadela a mano"
                        ),
                    )
                )
            elif nkind.startswith(("suscripcion iic", "reembolso iic")):
                skipped.add(
                    "type",
                    f"{kind}: los fondos se importan desde el export de Operaciones de fondos (trae ISIN, titulos y precio)",
                    row_no,
                )
            elif "traspaso" in nkind:
                skipped.add(
                    "type",
                    f"{kind}: traspaso de fondos, se importa desde el export de Operaciones de fondos",
                    row_no,
                )
            else:
                skipped.add(
                    "type",
                    f"movimiento de efectivo ({kind or 'sin tipo'}), no es una operacion de cartera",
                    row_no,
                )
        warnings.extend(skipped.warnings())
        response = _response(len(data), [], [], warnings, self.name)
        # «Saldo Final» (fecha, concepto expandido, importe en la ultima
        # columna): ancla de caja del extracto en EUR, como el resto de
        # importes de este export. No se aplica a la caja de la cartera.
        for row in rows:
            if len(row) > 1 and _norm(row[1].text).startswith("saldo final"):
                amount = _es_number(row[-1].text)
                if amount is not None:
                    response.reconciliation = ImportReconciliation(
                        statement_cash=[
                            ImportStatementCash(
                                currency="EUR",
                                amount=float(amount),
                                as_of=_iso_date(_cell_text(row, 0)),
                                source="myinvestor_saldo_final",
                            )
                        ]
                    )
        return response


FUNDS_PARSER = MyInvestorFundsParser()
MOVEMENTS_PARSER = MyInvestorMovementsParser()
