"""Interactive Brokers: Activity Statement CSV de secciones apiladas.

Formato segun la documentacion oficial de IBKR (Activity Statement en CSV: cada
fila empieza por el nombre de la seccion y ``Header``/``Data``/``SubTotal``/
``Total``) y NO verificado contra un export real. Es una via alternativa a la
Flex Query, que ya importa ``ibkr_import_service`` (no se toca).

- Deteccion por la cabecera ``Statement,Header,Field Name,Field Value``.
- Solo la seccion Trades, leida por NOMBRE de columna de su fila Header (puede
  repetirse y cambiar). Las filas SubTotal/Total son agregados y no se leen.
- Importa ``Stocks`` (los ETF van como Stocks). Otras categorias (opciones,
  forex, futuros, bonos...) se avisan agrupadas. Si el fichero trae filas
  ``Order`` se importan esas (una por orden); si no, las ``Trade``. ``ClosedLot``
  y los discriminadores desconocidos se avisan: duplicarian ventas.
- Cantidad con signo (negativa = venta); |Proceeds| debe cuadrar con
  cantidad x precio y su signo ser contrario al de la cantidad; si no, aviso.
  La comision (Comm/Fee) va en la fila como ``fees``.
- Ticker: el ISIN de la seccion Financial Instrument Information si esta; si no,
  el simbolo de IBKR (se avisa: no trae el mercado).
- Dividendos y retenciones (secciones Dividends / Withholding Tax, columnas
  Currency/Date/Description/Amount): el simbolo (y a veces el ISIN) va al
  principio de la descripcion; sin simbolo reconocible se avisa, no se
  asigna a un valor inventado. Signo contrario al esperado (reversion o
  devolucion) se avisa y no entra.
- Open Positions se contrasta con la variacion neta importada por valor: si
  no coincide se avisa (periodo parcial, split u operacion corporativa no
  importada); nunca se ajusta la posicion en silencio.
- Las demas secciones con datos (intereses, depositos, acciones
  corporativas, Cash Report...) se avisan con su recuento; no se importan.
  El interes de cuenta no tiene valor al que colgar la pata en la vista
  previa (ticker obligatorio): la via Flex si lo importa.
- Sin identificador de operacion en el extracto, no hay dedupe dentro del
  fichero (dos ejecuciones identicas son dos); el commit deduplica por identidad
  economica como siempre.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from app.services.broker_import.common import (
    SkipLedger,
    amount_matches,
    amount_mismatch,
    header_index,
    material_mismatch,
    mismatch_warning,
)
from app.services.transaction_import_service import (
    _ISIN_RE,
    _MAX_NUMERIC_20_6,
    _MIN_STORED_QUANTITY,
    ParsedTransaction,
    RowValidationError,
    TransactionImportPreviewResponse,
    _is_ticker_shape,
    normalize_currency_cell,
)

_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})|^(\d{4})(\d{2})(\d{2})(?!\d)")
_REQUIRED = ("symbol", "date/time", "quantity", "t. price", "proceeds", "currency")
_QUIET_SECTIONS = {
    "statement",
    "account information",
    "financial instrument information",
    "codes",
    "notes/legal notes",
}
_CASH_SECTIONS = {"dividends": "dividend", "withholding tax": "withholding"}
_CASH_REQUIRED = ("currency", "date", "description", "amount")
# «AAPL(US0378331005) Cash Dividend ...» o «AAPL Cash Dividend ...»
_CASH_SYMBOL_RE = re.compile(
    r"^\s*([A-Za-z0-9][A-Za-z0-9.\-]*)(?:\(([A-Z]{2}[A-Z0-9]{9}[0-9])\))?\s"
)


def _num(raw: str) -> Decimal | None:
    token = raw.replace(",", "").strip()
    if not token:
        return None
    try:
        value = Decimal(token)
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def _day(raw: str) -> str | None:
    m = _DATE_RE.match(raw.strip())
    if not m:
        return None
    parts = [g for g in m.groups() if g is not None]
    try:
        return date(int(parts[0]), int(parts[1]), int(parts[2])).isoformat()
    except ValueError:
        return None


class IbkrActivityParser:
    name = "ibkr_activity_statement"

    def matches(self, headers: list[str]) -> bool:
        return [h.strip().lower() for h in headers[:4]] == [
            "statement",
            "header",
            "field name",
            "field value",
        ]

    def parse(self, headers: list[str], rows: list[list[str]]) -> TransactionImportPreviewResponse:
        isin_by_symbol, name_by_symbol = self._isins(rows)
        has_order = any(
            len(r) > 2 and r[0] == "Trades" and r[1] == "Data" and r[2].strip().lower() == "order"
            for r in rows
        )
        wanted = "order" if has_order else "trade"
        items: list[ParsedTransaction] = []
        errors: list[RowValidationError] = []
        skipped = SkipLedger()
        section_rows: dict[str, list[int]] = {}
        symbol_fallback = 0
        mismatch_warnings: list[RowValidationError] = []
        trade_header: dict[str, int] | None = None
        section_headers: dict[str, dict[str, int]] = {}
        open_positions: dict[str, tuple[Decimal, int]] = {}
        counted = 0

        for row_no, row in enumerate(rows, start=2):
            section, kind = (row[0].strip(), row[1].strip()) if len(row) > 1 else ("", "")
            if section != "Trades":
                lower = section.lower()
                if kind == "Header" and (lower in _CASH_SECTIONS or lower == "open positions"):
                    section_headers[lower] = header_index(row[2:])
                elif kind == "Data" and lower in _CASH_SECTIONS:
                    counted += 1
                    self._cash_leg(
                        row_no, row[2:], section_headers.get(lower),
                        _CASH_SECTIONS[lower], isin_by_symbol, name_by_symbol,
                        items, errors, skipped,
                    )
                elif kind == "Data" and lower == "open positions":
                    self._open_position(
                        row_no, row[2:], section_headers.get(lower),
                        isin_by_symbol, open_positions,
                    )
                elif kind == "Data" and lower not in _QUIET_SECTIONS:
                    section_rows.setdefault(section, []).append(row_no)
                continue
            if kind == "Header":
                trade_header = header_index(row[2:])
                continue
            if kind != "Data":
                continue  # SubTotal / Total: agregados
            counted += 1
            if trade_header is None or not all(c in trade_header for c in _REQUIRED):
                errors.append(
                    RowValidationError(
                        row_number=row_no,
                        field="header",
                        message="Fila Trades sin cabecera con las columnas esperadas",
                    )
                )
                continue
            data = row[2:]

            def cell(name: str, data: list[str] = data, header: dict[str, int] = trade_header) -> str:
                i = header.get(name, -1)
                return data[i].strip() if 0 <= i < len(data) else ""

            discriminator = cell("datadiscriminator")
            if discriminator.lower() != wanted:
                skipped.add(
                    "type",
                    f"fila Trades de tipo {discriminator or 'vacio'}: se importa solo el nivel {wanted.capitalize()} para no duplicar",
                    row_no,
                )
                continue
            category = cell("asset category")
            if category.lower() != "stocks":
                skipped.add(
                    "type",
                    f"categoria {category or 'vacia'} no soportada (solo Stocks): anadela a mano",
                    row_no,
                )
                continue
            day = _day(cell("date/time"))
            if day is None:
                errors.append(
                    RowValidationError(
                        row_number=row_no,
                        field="date",
                        message="Fecha ausente o no valida",
                        raw_value=cell("date/time") or None,
                    )
                )
                continue
            try:
                currency = normalize_currency_cell(cell("currency"))
            except ValueError as exc:
                errors.append(
                    RowValidationError(
                        row_number=row_no,
                        field="currency",
                        message=str(exc),
                        raw_value=cell("currency") or None,
                    )
                )
                continue
            qty, price, proceeds = _num(cell("quantity")), _num(cell("t. price")), _num(cell("proceeds"))
            fee_raw = cell("comm/fee")
            fee = _num(fee_raw) if fee_raw else Decimal(0)
            if qty is None or price is None or proceeds is None or fee is None:
                errors.append(
                    RowValidationError(
                        row_number=row_no,
                        field="quantity",
                        message="Cantidad, precio, importe o comision ausentes o no numericos",
                    )
                )
                continue
            shares = abs(qty)
            if (
                shares < _MIN_STORED_QUANTITY
                or price <= 0
                or shares > _MAX_NUMERIC_20_6
                or price > _MAX_NUMERIC_20_6
                or abs(fee) > _MAX_NUMERIC_20_6
            ):
                errors.append(
                    RowValidationError(
                        row_number=row_no, field="quantity", message="Cantidad o precio fuera de rango"
                    )
                )
                continue
            if (qty > 0) == (proceeds > 0):
                skipped.add(
                    "amount",
                    "signo del importe (Proceeds) incoherente con la cantidad: no se importa",
                    row_no,
                )
                continue
            if not amount_matches(shares * price, abs(proceeds), Decimal(0)):
                skipped.add(
                    "amount",
                    "Proceeds no cuadra con cantidad x precio: no se importa un coste sin contrastar, anadela a mano",
                    row_no,
                )
                continue
            diff = amount_mismatch(shares * price, abs(proceeds), Decimal(0))
            if material_mismatch(shares * price, diff):
                mismatch_warnings.append(mismatch_warning(row_no, diff, currency))
            symbol = cell("symbol")
            ticker = isin_by_symbol.get(symbol)
            if ticker is None:
                if not _is_ticker_shape(symbol):
                    skipped.add("symbol", "simbolo ausente o con forma no valida: anadela a mano", row_no)
                    continue
                ticker = symbol
                symbol_fallback += 1
            items.append(
                ParsedTransaction(
                    row_number=row_no,
                    ticker=ticker,
                    date=day,
                    action="buy" if qty > 0 else "sell",
                    quantity=float(shares),
                    price=float(price),
                    fees=float(abs(fee)),
                    currency=currency,
                    name=name_by_symbol.get(symbol) or (ticker if _ISIN_RE.fullmatch(ticker) else None),
                )
            )

        warnings = skipped.warnings() + mismatch_warnings
        # Contraste Open Positions vs variacion neta importada: un split o
        # un periodo parcial hacen que no coincidan; se declara, no se ajusta.
        net: dict[str, Decimal] = {}
        for item in items:
            if item.action in ("buy", "sell"):
                delta = Decimal(str(item.quantity))
                net[item.ticker] = net.get(item.ticker, Decimal(0)) + (
                    delta if item.action == "buy" else -delta
                )
        for ticker, (held, row_no) in sorted(open_positions.items()):
            imported = net.get(ticker, Decimal(0))
            if imported != held:
                warnings.append(
                    RowValidationError(
                        row_number=row_no,
                        field="section",
                        message=(
                            f"Open Positions: {ticker} figura con {held} titulos y las "
                            f"operaciones importadas suman {imported}: puede ser un "
                            "periodo parcial, un split o una operacion corporativa "
                            "no importada; revisa la posicion antes de confirmar"
                        ),
                    )
                )
        if symbol_fallback:
            warnings.append(
                RowValidationError(
                    row_number=0,
                    field="symbol",
                    message=f"{symbol_fallback} operacion(es) usan el simbolo de IBKR como ticker (sin ISIN en Financial Instrument Information; el simbolo no indica el mercado): revisalo",
                )
            )
        for section, nums in section_rows.items():
            warnings.append(
                RowValidationError(
                    row_number=nums[0],
                    field="section",
                    message=f"Seccion {section}: {len(nums)} fila(s) de datos no se importan (se leen Trades, Dividends y Withholding Tax); anadelas a mano si hacen falta",
                )
            )
        return TransactionImportPreviewResponse(
            success=not errors,
            total_rows=counted,
            valid_rows_count=len(items),
            invalid_rows_count=len({e.row_number for e in errors}),
            detected_columns={"broker": self.name},
            preview_items=items,
            errors=errors,
            warnings=warnings,
        )

    @staticmethod
    def _cash_leg(row_no, data, header, action, isin_by_symbol, name_by_symbol,
                  items, errors, skipped) -> None:
        """Dividendo/retencion de su seccion: simbolo al inicio de la descripcion."""
        if header is None or not all(c in header for c in _CASH_REQUIRED):
            errors.append(
                RowValidationError(
                    row_number=row_no,
                    field="header",
                    message=f"Fila de {action} sin cabecera con las columnas esperadas",
                )
            )
            return

        def cell(name: str) -> str:
            i = header.get(name, -1)
            return data[i].strip() if 0 <= i < len(data) else ""

        day = _day(cell("date"))
        amount = _num(cell("amount"))
        if day is None or amount is None or amount == 0:
            errors.append(
                RowValidationError(
                    row_number=row_no, field="amount",
                    message="Fecha o importe de dividendo/retencion ausentes o no validos",
                )
            )
            return
        if abs(amount) > _MAX_NUMERIC_20_6:
            errors.append(
                RowValidationError(row_number=row_no, field="amount", message="Importe fuera de rango")
            )
            return
        try:
            currency = normalize_currency_cell(cell("currency"))
        except ValueError as exc:
            errors.append(
                RowValidationError(
                    row_number=row_no, field="currency", message=str(exc),
                    raw_value=cell("currency") or None,
                )
            )
            return
        if (action == "dividend") != (amount > 0):
            skipped.add(
                "amount",
                "dividendo negativo o devolucion de retencion (signo contrario): no se importa",
                row_no,
            )
            return
        match = _CASH_SYMBOL_RE.match(cell("description"))
        symbol = match.group(1) if match else ""
        ticker = (match.group(2) if match else None) or isin_by_symbol.get(symbol)
        if ticker is None:
            if not _is_ticker_shape(symbol):
                skipped.add(
                    "symbol",
                    "dividendo/retencion sin simbolo reconocible en la descripcion: anadelo a mano",
                    row_no,
                )
                return
            ticker = symbol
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
                name=name_by_symbol.get(symbol) or (ticker if _ISIN_RE.fullmatch(ticker) else None),
            )
        )

    @staticmethod
    def _open_position(row_no, data, header, isin_by_symbol, open_positions) -> None:
        if header is None or "symbol" not in header or "quantity" not in header:
            return
        def cell(name: str) -> str:
            i = header.get(name, -1)
            return data[i].strip() if 0 <= i < len(data) else ""

        if "asset category" in header and cell("asset category").lower() != "stocks":
            return
        if "datadiscriminator" in header and cell("datadiscriminator").lower() not in ("summary", ""):
            return
        qty = _num(cell("quantity"))
        symbol = cell("symbol")
        if qty is None or not symbol:
            return
        ticker = isin_by_symbol.get(symbol, symbol)
        open_positions[ticker] = (qty, row_no)

    @staticmethod
    def _isins(rows: list[list[str]]) -> tuple[dict[str, str], dict[str, str]]:
        out: dict[str, str] = {}
        names: dict[str, str] = {}
        head: dict[str, int] | None = None
        for row in rows:
            if len(row) < 2 or row[0] != "Financial Instrument Information":
                continue
            if row[1] == "Header":
                head = header_index(row[2:])
            elif row[1] == "Data" and head and "symbol" in head and "security id" in head:
                data = row[2:]
                sym = data[head["symbol"]].strip() if head["symbol"] < len(data) else ""
                sid = data[head["security id"]].strip().upper() if head["security id"] < len(data) else ""
                if sym and _ISIN_RE.fullmatch(sid):
                    out.setdefault(sym, sid)
                    if "description" in head and head["description"] < len(data):
                        desc = data[head["description"]].strip()
                        if desc:
                            names.setdefault(sym, desc[:200])
        return out, names


PARSER = IbkrActivityParser()
