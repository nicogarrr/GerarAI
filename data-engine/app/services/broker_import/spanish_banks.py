"""Banca española: Indexa/Finizens, ING, Renta 4 (Norma 43) y Self Bank.

Formatos investigados en fuentes públicas (2026-12-12); ninguno verificado
contra un extracto real anonimizado todavía, así que los parsers son
tolerantes por cabeceras y NUNCA inventan la asignación de un movimiento a
un valor:

- Indexa Capital: su área de Transacciones descarga dos CSV, «transacciones
  realizadas» y «movimientos en cuenta corriente». Del primero consta en
  guías públicas que la columna de concepto trae SUSCRIPCIÓN / SUSCRIPCIÓN
  POR TRASPASO / REEMBOLSO (por traspaso) y que hay una columna «Código
  ISIN»; del segundo, que el concepto trae TRANSFERENCIA SEPA, comisiones
  y suscripciones, con columna Importe. El resto de cabeceras no está
  documentado oficialmente: se mapean por sinónimos (fecha, participaciones,
  precio/valor liquidativo, importe, fondo) y el importe se contrasta con
  participaciones x precio antes de importar.
  Fuentes: https://forocoches.com/foro/showthread.php?t=10311843 y
  https://support.indexacapital.com/es/esp/informacion-cuenta
- Finizens: no publica formato de descarga; su cartera está depositada en
  Inversis (como MyInvestor), así que el export HTML de Inversis ya entra
  por ``myinvestor`` y un CSV de fondos con las cabeceras de arriba entra
  por el parser de fondos. Sin extracto real no se afirma más.
  Fuente: https://ayuda.finizens.com/hc/es/articles/4409338774161--Qu%C3%A9-informaci%C3%B3n-recibir%C3%A9-de-Finizens
- ING España: el Excel de movimientos de cuenta trae unas filas previas con
  los datos de la cuenta y después la tabla F. VALOR, CATEGORÍA,
  SUBCATEGORÍA, DESCRIPCIÓN, COMENTARIO, IMPORTE (€), SALDO (€) (máx. 250
  movimientos por descarga). NO trae ISIN, títulos ni precio: es un
  extracto de efectivo. Se verifica la cadena de saldos al céntimo y cada
  dividendo/compraventa se avisa fila a fila para añadirlo a mano, como
  los Movimientos de MyInvestor.
  Fuentes: https://www.aurioapp.com/guias/importar/ing y
  https://netoapp.es/blog/exportar-movimientos-ing-excel/
- Renta 4: documenta oficialmente la descarga de movimientos en Norma 43
  (.TXT, por cuenta y rango de fechas, contratación o liquidación). La
  Norma 43 (Cuaderno 43 AEB/CECA/UNACC) es ancho fijo de 80 caracteres:
  11 cabecera con saldo inicial, 22 movimiento, 23 concepto, 33 totales y
  saldo final, 88 fin de fichero. Se contrasta saldo inicial - debe +
  haber = saldo final y los totales del registro 33 al céntimo. Tampoco
  trae ISIN: dividendos y compraventas se avisan fila a fila.
  Fuentes: https://www.r4.com/centro-de-ayuda/articulo/como-descargar-los-movimientos-en-formato-norma-43
  y https://dpi-systems.com/es/innovacion/norma-43-fichero-bancario
- Self Bank (Singular Bank): su ayuda solo documenta extracto mensual
  descargable y consulta de movimientos, sin formato máquina público. Un
  Excel/CSV de movimientos con fecha/concepto/importe/saldo entra por el
  parser genérico de banca española; si trae ISIN/títulos/precio, por el
  de fondos. Pendiente de extracto real anonimizado para afirmar más.
  Fuente: https://www.selfbank.es/ayuda/preguntas-frecuentes/cuentas/como-puedo-tener-un-extracto-de-mi-cuenta

Política común (la de ``broker_import``): ninguna fila se descarta en
silencio, ningún dato se inventa y los avisos no llevan IBAN ni número de
cuenta. Las patas llevan el banco en ``notes`` para que el historial de
transacciones conserve la procedencia por cuenta/entidad.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date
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


def _norm(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]", "", plain.lower())


def _norm_text(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", plain.lower()).strip()


_SYNONYMS: dict[str, tuple[str, ...]] = {
    "isin": ("isin", "codigoisin"),
    "date": ("fecha", "fechavalor", "fvalor", "fechaoperacion", "fechaejecucion",
             "fechacontratacion", "fechaliquidacion", "dia"),
    "balance": ("saldo", "saldoeur", "saldofinal"),
    "amount": ("importe", "importeneto", "importeeur", "efectivo", "total"),
    "quantity": ("participaciones", "titulos", "unidades",
                 "numerodeparticipaciones", "numerotitulos", "cantidad"),
    "price": ("precio", "valorliquidativo", "preciounitario", "vl", "cotizacion"),
    "fees": ("comision", "comisiones", "gastos"),
    "currency": ("divisa", "moneda", "currency"),
    "ref": ("referencia", "numerodeoperacion", "noperacion", "idoperacion",
            "referenciaoperacion"),
    "category": ("categoria",),
    "subcategory": ("subcategoria",),
    "comment": ("comentario",),
    "name": ("fondo", "nombre", "valor", "producto", "denominacion", "activo",
             "descripcionvalor", "nombredelfondo"),
    "concept": ("concepto", "tipodeoperacion", "tipooperacion", "tipo",
                "operacion", "movimiento", "descripcion"),
}


def _column_map(headers: list[str]) -> dict[str, int]:
    """Campo -> columna por cabecera normalizada exacta; cada columna, un campo."""
    normalized = [_norm(h) for h in headers]
    mapping: dict[str, int] = {}
    used: set[int] = set()
    # «descripcion» es el concepto en un extracto de efectivo (ING) y el
    # nombre del valor cuando ya hay columna de concepto/tipo (fondos).
    has_concept = any(
        n in ("concepto", "tipodeoperacion", "tipooperacion", "tipo", "operacion")
        for n in normalized
    )
    for field, synonyms in _SYNONYMS.items():
        for synonym in synonyms:
            if field == "concept" and synonym == "descripcion" and has_concept:
                continue
            for i, n in enumerate(normalized):
                if i not in used and n == synonym:
                    mapping[field] = i
                    used.add(i)
                    break
            if field in mapping:
                break
    if has_concept and "name" not in mapping:
        for i, n in enumerate(normalized):
            if i not in used and n == "descripcion":
                mapping["name"] = i
                break
    return mapping


def _response(total, items, errors, warnings, name, statement_cash=None) -> TransactionImportPreviewResponse:
    return TransactionImportPreviewResponse(
        success=not errors,
        total_rows=total,
        valid_rows_count=len(items),
        invalid_rows_count=len({e.row_number for e in errors if e.row_number > 0}),
        detected_columns={"broker": name},
        preview_items=items,
        errors=errors,
        warnings=warnings,
        # Ancla de cuadre: el saldo final LEIDO del extracto, fechado y con
        # su fuente (como DEGIRO/MyInvestor). _reconcile lo conserva y la UI
        # lo pinta junto a la caja de las patas; nunca se aplica a la caja.
        reconciliation=(
            ImportReconciliation(statement_cash=statement_cash) if statement_cash else None
        ),
    )


def _cell(row: list[str], mapping: dict[str, int], field: str) -> str:
    i = mapping.get(field, -1)
    return row[i].strip() if 0 <= i < len(row) else ""


def _is_empty(row: list[str]) -> bool:
    return not any((c or "").strip() for c in row)


_BUY_WORDS = ("suscrip", "alta", "compra", "adquisicion", "traspaso de entrada", "entrada")
_SELL_WORDS = ("reembolso", "baja", "venta", "traspaso de salida", "salida")


class FundTransactionsParser:
    """Transacciones de fondos Indexa/Finizens (y banca ES con ISIN+títulos+precio)."""

    name = "indexa_finizens_transacciones"
    notes_label = "Indexa/Finizens"

    def matches(self, headers: list[str]) -> bool:
        mapping = _column_map(headers)
        if not {"isin", "date", "quantity", "price", "concept"} <= mapping.keys():
            return False
        # Cantidad genérica no basta: sin «participaciones/títulos/unidades»
        # es el CSV genérico o DEGIRO, que tienen su propio camino.
        qty_header = _norm(headers[mapping["quantity"]])
        return qty_header in ("participaciones", "titulos", "unidades",
                              "numerodeparticipaciones", "numerotitulos")

    def parse(self, headers: list[str], rows: list[list[str]]) -> TransactionImportPreviewResponse:
        mapping = _column_map(headers)
        numeric_cols = [mapping[k] for k in ("quantity", "price", "amount", "fees") if k in mapping]
        mark = file_decimal_mark(rows, numeric_cols)
        items: list[ParsedTransaction] = []
        errors: list[RowValidationError] = []
        warnings: list[RowValidationError] = []
        skipped = SkipLedger()
        total = 0
        switch_rows = 0
        for row_no, row in enumerate(rows, start=2):
            if _is_empty(row):
                continue
            total += 1
            concept = _cell(row, mapping, "concept")
            kind = _norm_text(concept)
            if "dividendo" in kind or "cupon" in kind:
                action = "dividend"
            elif kind.startswith(_SELL_WORDS) or "reembolso" in kind:
                action = "sell"
            elif kind.startswith(_BUY_WORDS) or "suscrip" in kind:
                action = "buy"
            else:
                skipped.add("type", f"tipo de operacion no soportado ({concept or 'vacio'}): anadela a mano", row_no)
                continue
            isin = _cell(row, mapping, "isin").upper()
            if not _ISIN_RE.fullmatch(isin):
                errors.append(RowValidationError(
                    row_number=row_no, field="isin",
                    message="ISIN ausente o no valido", raw_value=isin or None))
                continue
            try:
                day = parse_flexible_date(_cell(row, mapping, "date")).isoformat()
            except ValueError as exc:
                errors.append(RowValidationError(
                    row_number=row_no, field="date", message=str(exc),
                    raw_value=_cell(row, mapping, "date") or None))
                continue
            try:
                currency = normalize_currency_cell(_cell(row, mapping, "currency"))
            except ValueError as exc:
                errors.append(RowValidationError(
                    row_number=row_no, field="currency", message=str(exc),
                    raw_value=_cell(row, mapping, "currency") or None))
                continue
            name = _cell(row, mapping, "name") or isin
            ref = _cell(row, mapping, "ref")
            amount = number_or_none(_cell(row, mapping, "amount"), mark)
            if action == "dividend":
                if amount is None or amount == 0:
                    skipped.add("amount", "dividendo sin importe en el extracto: no se importa un importe inventado", row_no)
                    continue
                items.append(ParsedTransaction(
                    row_number=row_no, ticker=isin, date=day, action="dividend",
                    quantity=1.0, price=float(abs(amount)), fees=0.0,
                    currency=currency, name=name, notes=self.notes_label,
                    external_ref=f"fondos_es:{ref}" if ref else None))
                continue
            qty = number_or_none(_cell(row, mapping, "quantity"), mark)
            price = number_or_none(_cell(row, mapping, "price"), mark)
            fees = number_or_none(_cell(row, mapping, "fees"), mark) or Decimal(0)
            if qty is None or price is None:
                errors.append(RowValidationError(
                    row_number=row_no, field="quantity",
                    message="Participaciones o precio ausentes o no numericos"))
                continue
            qty, price, fees = abs(qty), abs(price), abs(fees)
            if qty < _MIN_STORED_QUANTITY or price <= 0 or qty > _MAX_NUMERIC_20_6 or price > _MAX_NUMERIC_20_6:
                errors.append(RowValidationError(
                    row_number=row_no, field="quantity",
                    message="Participaciones o precio fuera de rango"))
                continue
            if amount is not None:
                if not amount_matches(qty * price, abs(amount), fees):
                    skipped.add(
                        "amount",
                        "importe que no cuadra con participaciones x precio: no se importa un coste sin contrastar, revisala y anadela a mano",
                        row_no)
                    continue
                diff = amount_mismatch(qty * price, abs(amount), fees)
                if material_mismatch(qty * price, diff):
                    warnings.append(mismatch_warning(row_no, diff, currency))
            if "traspaso" in kind:
                switch_rows += 1
            items.append(ParsedTransaction(
                row_number=row_no, ticker=isin, date=day, action=action,
                quantity=float(qty), price=float(price), fees=float(fees),
                currency=currency, name=name, notes=self.notes_label,
                external_ref=f"fondos_es:{ref}" if ref else None))
        warnings.extend(skipped.warnings())
        if switch_rows:
            warnings.append(RowValidationError(
                row_number=0, field="type",
                message=(f"{switch_rows} traspaso(s) entran como compra o venta al valor liquidativo "
                         "de la operacion: el coste fiscal de origen NO se traslada, revisalo")))
        return _response(total, items, errors, warnings, self.name)


_TRADE_LIKE = ("dividendo", "cupon", "compra", "venta", "suscrip", "reembolso",
               "amortizacion", "valores", "fondo")


class SpanishCashStatementParser:
    """Movimientos de efectivo banca ES (ING, Renta 4 Excel, Self Bank, Indexa cuenta).

    Sin ISIN/títulos/precio no hay pata que importar sin inventarla: la
    vista previa concilia la cadena de saldos al céntimo y avisa cada
    dividendo/compraventa fila a fila; el resto va agrupado.
    """

    name = "banca_es_movimientos"

    def matches(self, headers: list[str]) -> bool:
        mapping = _column_map(headers)
        if not {"date", "concept", "amount"} <= mapping.keys():
            return False
        if {"isin", "quantity", "price"} <= mapping.keys():
            return False  # eso es el parser de fondos, que sí importa patas
        # Sin saldo ni categoría, fecha+concepto+importe es demasiado
        # genérico para reclamarlo como extracto bancario.
        return "balance" in mapping or "category" in mapping

    def parse(self, headers: list[str], rows: list[list[str]]) -> TransactionImportPreviewResponse:
        mapping = _column_map(headers)
        numeric_cols = [mapping[k] for k in ("amount", "balance") if k in mapping]
        mark = file_decimal_mark(rows, numeric_cols)
        errors: list[RowValidationError] = []
        warnings: list[RowValidationError] = []
        skipped = SkipLedger()
        total = 0
        chain: list[tuple[int, str, Decimal, Decimal]] = []  # fila, dia, importe, saldo
        movements_total = Decimal(0)
        for row_no, row in enumerate(rows, start=2):
            if _is_empty(row):
                continue
            total += 1
            concept = _cell(row, mapping, "concept")
            category = _cell(row, mapping, "category")
            amount = number_or_none(_cell(row, mapping, "amount"), mark)
            balance = number_or_none(_cell(row, mapping, "balance"), mark)
            day_raw = _cell(row, mapping, "date")
            try:
                day = parse_flexible_date(day_raw).isoformat() if day_raw else ""
            except ValueError:
                day = ""
            if amount is None or not day:
                errors.append(RowValidationError(
                    row_number=row_no, field="amount" if amount is None else "date",
                    message="Movimiento sin fecha o importe legible: no se puede conciliar"))
                continue
            movements_total += amount
            if balance is not None:
                chain.append((row_no, day, amount, balance))
            kind = _norm_text(f"{category} {concept}")
            if any(word in kind for word in _TRADE_LIKE):
                warnings.append(RowValidationError(
                    row_number=row_no, field="type",
                    message=(f"Omitida: {concept or category}, importe {amount:.2f} EUR el {day}. "
                             "Este extracto de efectivo no trae ISIN, titulos ni precio: no se asigna "
                             "a un valor sin inventarlo, anadela a mano")))
            else:
                label = category or "sin categoria"
                skipped.add("type", f"movimiento de efectivo ({label}), no es una operacion de cartera", row_no)
        warnings.extend(skipped.warnings())
        balance_warnings, closing = self._balance_check(chain, movements_total, errors)
        warnings.extend(balance_warnings)
        if not chain:
            warnings.append(RowValidationError(
                row_number=0, field="balance",
                message=("El extracto no trae columna de saldo: la suma de movimientos "
                         f"es {movements_total:.2f} EUR y no se puede contrastar contra un saldo final")))
        # El ancla se emite tambien si la cadena rompe: el saldo final es el
        # que declara el extracto y la ruptura ya va como error visible;
        # ocultarlo dejaba al usuario ajustando la caja sin cifra de cuadre.
        statement_cash = [ImportStatementCash(
            currency="EUR", amount=float(closing[1]), as_of=closing[0],
            source=f"{self.name}_saldo_final")] if closing else None
        return _response(total, [], errors, warnings, self.name,
                         statement_cash=statement_cash)

    @staticmethod
    def _balance_check(chain, movements_total, errors):
        """Cadena de saldos al céntimo y saldo final (dia, importe) del extracto.

        El sentido de la cadena lo mandan las fechas (ING/Self Bank listan
        del movimiento mas reciente al mas antiguo); solo si todas caen el
        mismo dia se decide por el sentido con menos rupturas, como antes.
        """
        if not chain:
            return [], None
        cent = Decimal("0.005")

        def breaks(descending: bool) -> list[tuple[int, Decimal]]:
            out = []
            for i in range(len(chain) - 1):
                row_no, _day, amount, balance = chain[i]
                next_balance = chain[i + 1][3]
                expected = next_balance + amount if descending else balance + chain[i + 1][2]
                actual = balance if descending else next_balance
                if abs(actual - expected) > cent:
                    out.append((row_no if descending else chain[i + 1][0], actual - expected))
            return out

        if chain[0][1] > chain[-1][1]:
            descending = True
        elif chain[0][1] < chain[-1][1]:
            descending = False
        else:
            descending = len(breaks(True)) <= len(breaks(False))
        closing_row = chain[0] if descending else chain[-1]
        closing = (closing_row[1], closing_row[3])
        if len(chain) < 2:
            return [], closing
        found = breaks(descending)
        opening = closing[1] - movements_total
        if not found:
            return [RowValidationError(
                row_number=0, field="balance",
                message=(f"Saldo del extracto cuadra al centimo en {len(chain)} movimientos: "
                         f"saldo inicial {opening:.2f} EUR + movimientos {movements_total:.2f} EUR "
                         f"= saldo final {closing[1]:.2f} EUR"))], closing
        row_no, diff = found[0]
        errors.append(RowValidationError(
            row_number=row_no, field="balance",
            message=(f"La cadena de saldos no cuadra: diferencia de {diff:.2f} EUR en esta fila "
                     f"({len(found)} ruptura(s) en {len(chain)} movimientos); puede faltar un "
                     "movimiento o sobrar una fila del periodo")))
        return [], closing


class IngMovementsParser(SpanishCashStatementParser):
    name = "ing_movimientos"

    def matches(self, headers: list[str]) -> bool:
        normalized = {_norm(h) for h in headers}
        return {"fvalor", "categoria", "subcategoria", "descripcion", "importe", "saldo"} <= normalized


# --- Norma 43 (Renta 4 y banca española) -------------------------------------

_CURRENCY_BY_CODE = {"978": "EUR", "840": "USD", "826": "GBP", "756": "CHF"}


def _n43_lines(file_bytes: bytes) -> list[str] | None:
    try:
        text = file_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = file_bytes.decode("cp850", errors="replace")
    lines = [line.rstrip("\r\n") for line in text.splitlines() if line.strip()]
    if len(lines) < 3:
        return None
    if not (lines[0].startswith("11") and lines[-1].startswith("88")):
        return None
    if not all(line[:2] in ("11", "22", "23", "24", "33", "88") for line in lines):
        return None
    return [line.ljust(80) for line in lines]


def looks_like_norma43(file_bytes: bytes) -> bool:
    return _n43_lines(file_bytes) is not None


def _n43_date(raw: str) -> str | None:
    try:
        return date(2000 + int(raw[0:2]), int(raw[2:4]), int(raw[4:6])).isoformat()
    except (ValueError, IndexError):
        return None


def _n43_amount(raw: str) -> Decimal:
    return Decimal(int(raw or "0")) / 100


def preview_norma43(file_bytes: bytes) -> TransactionImportPreviewResponse:
    lines = _n43_lines(file_bytes)
    if lines is None:
        raise ValueError("El archivo no es un Norma 43 reconocible (registros 11/22/23/33/88)")
    errors: list[RowValidationError] = []
    warnings: list[RowValidationError] = []
    skipped = SkipLedger()
    total_movements = 0
    account_no = 0
    opening: Decimal | None = None
    currency = "EUR"
    debe = haber = Decimal(0)
    n_debe = n_haber = 0
    pending: dict | None = None
    statement_cash: list[ImportStatementCash] = []
    last_day: str | None = None  # ultimo movimiento de la cuenta en curso

    def flush_pending() -> None:
        nonlocal pending
        if pending is None:
            return
        text = " ".join(pending["texts"]).strip()
        kind = _norm_text(text)
        if any(word in kind for word in _TRADE_LIKE):
            warnings.append(RowValidationError(
                row_number=pending["row"], field="type",
                message=(f"Omitida: {text or 'movimiento de valores'}, importe "
                         f"{pending['amount']:.2f} {currency} el {pending['day']}. La Norma 43 no "
                         "trae ISIN, titulos ni precio: no se asigna a un valor sin inventarlo, "
                         "anadela a mano")))
        else:
            skipped.add("type", f"movimiento de efectivo (concepto comun {pending['common']}), "
                                "no es una operacion de cartera", pending["row"])
        pending = None

    for row_no, line in enumerate(lines, start=1):
        code = line[:2]
        if code == "11":
            flush_pending()
            account_no += 1
            opening = _n43_amount(line[33:47])
            if line[32] == "1":  # deudor
                opening = -opening
            currency = _CURRENCY_BY_CODE.get(line[47:50].strip(), "EUR")
            debe = haber = Decimal(0)
            n_debe = n_haber = 0
            last_day = None
        elif code == "22":
            flush_pending()
            total_movements += 1
            amount = _n43_amount(line[28:42])
            signed = -amount if line[27] == "1" else amount
            if line[27] == "1":
                debe += amount
                n_debe += 1
            else:
                haber += amount
                n_haber += 1
            day = _n43_date(line[10:16])
            if day is not None and (last_day is None or day > last_day):
                last_day = day
            pending = {
                "row": row_no, "amount": signed, "common": line[22:24],
                "day": day or "fecha no legible", "texts": [],
            }
        elif code == "23" and pending is not None:
            pending["texts"].append(line[4:42].strip())
            pending["texts"].append(line[42:80].strip())
        elif code == "33":
            flush_pending()
            final = _n43_amount(line[59:73])
            if line[58] == "1":
                final = -final
            total_debe = _n43_amount(line[25:39])
            total_haber = _n43_amount(line[44:58])
            problems = []
            if opening is not None and opening - debe + haber != final:
                problems.append(
                    f"saldo inicial {opening:.2f} - debe {debe:.2f} + haber {haber:.2f} "
                    f"!= saldo final {final:.2f} (diferencia {opening - debe + haber - final:.2f})")
            if total_debe != debe or total_haber != haber:
                problems.append(
                    f"totales del registro 33 (debe {total_debe:.2f}, haber {total_haber:.2f}) "
                    f"!= suma de movimientos (debe {debe:.2f}, haber {haber:.2f})")
            if int(line[20:25] or 0) != n_debe or int(line[39:44] or 0) != n_haber:
                problems.append("el numero de apuntes del registro 33 no coincide con los movimientos")
            if problems:
                errors.append(RowValidationError(
                    row_number=row_no, field="balance",
                    message=f"Norma 43 cuenta {account_no} no cuadra al centimo: " + "; ".join(problems)))
            else:
                warnings.append(RowValidationError(
                    row_number=0, field="balance",
                    message=(f"Norma 43 cuenta {account_no} cuadra al centimo: saldo inicial "
                             f"{opening:.2f} {currency} - debe {debe:.2f} + haber {haber:.2f} "
                             f"= saldo final {final:.2f} {currency} ({n_debe + n_haber} movimientos)")))
            # Una ancla por cuenta (el registro 33 no trae fecha: la del
            # ultimo movimiento), tambien si no cuadra: el error ya es
            # visible y el saldo declarado es la cifra contra la que ajustar.
            statement_cash.append(ImportStatementCash(
                currency=currency, amount=float(final), as_of=last_day,
                source="norma43_saldo_final"))
    flush_pending()
    warnings.extend(skipped.warnings())
    return _response(total_movements, [], errors, warnings, "norma43_movimientos",
                     statement_cash=statement_cash or None)


FUND_PARSER = FundTransactionsParser()
ING_PARSER = IngMovementsParser()
CASH_PARSER = SpanishCashStatementParser()
