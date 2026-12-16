"""Servicio de importación masiva de transacciones desde CSV o Excel.

Fulfills: VAL-DATA-006 (y satisface VAL-DATA-007)
Expected Behavior:
- Subida de archivos CSV o Excel (XLSX)
- Mapeo flexible de columnas para ticker, date, quantity, price, action
- Soporte de múltiples formatos de fecha (YYYY-MM-DD, DD/MM/YYYY, MM/DD/YYYY, etc.)
- Validación estricta previa con informe detallado de errores por fila
- Modo vista previa (preview) para revisar antes de confirmar
- Inserción atómica y registro en el log de auditoría
"""

from __future__ import annotations

import codecs
import csv
import hashlib
import io
import math
import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.local_date import local_today
from app.core.tenancy import tenant_filters
from app.models.entities import Company, Transaction
from app.services.audit_service import record_audit_event
from app.services.document_ingestion_service import guard_ooxml_zip, guard_xlsx_dimensions
from app.services.number_parsing import parse_localized_number
from app.services.portfolio_ledger_service import PortfolioLedgerService, PortfolioOversellError
from app.services.tax_report_service import CASH_UNIT_QUANTITIES
from app.valuation.currency import is_currency_code


class RowValidationError(BaseModel):
    row_number: int
    field: str
    message: str
    raw_value: str | None = None


class ParsedTransaction(BaseModel):
    row_number: int
    ticker: str
    date: str
    action: str
    quantity: float
    price: float
    fees: float = 0.0
    currency: str = "EUR"
    # Mismo tope que POST /transactions: la nota va al raw_payload de cada pata.
    notes: str | None = Field(default=None, max_length=2000)
    # Nombre del valor tal como viene en el extracto del broker (Producto /
    # name / Valor / Description). Solo lo rellenan los importadores de
    # broker: con ISIN + nombre el commit puede registrar el valor sin
    # inventar un ticker; sin nombre, un ISIN desconocido sigue fallando.
    name: str | None = Field(default=None, max_length=200)

    @field_validator("name", mode="before")
    @classmethod
    def _truncate_name(cls, value: object) -> object:
        # Un Producto/Valor de extracto mas largo que la columna no debe
        # tumbar la vista previa entera con un ValidationError sin fila.
        return value[:200] if isinstance(value, str) else value
    # Identificador de la operacion en el extracto del broker, con namespace
    # ("trade_republic:<transaction_id>", "degiro:<ID Orden>", "xtb:<ID>",
    # "myinvestor:<n. operacion>"). Lo rellenan solo los importadores de
    # broker que lo traen; es la identidad de la pata al reimportar.
    external_ref: str | None = Field(default=None, max_length=120)

    @field_validator("external_ref", mode="before")
    @classmethod
    def _truncate_external_ref(cls, value: object) -> object:
        return value[:120] if isinstance(value, str) else value


class ImportPositionDelta(BaseModel):
    """Variacion neta de titulos que aplicaria el lote, por valor y divisa."""

    ticker: str
    currency: str
    quantity_delta: float
    legs: int


class ImportCashDelta(BaseModel):
    """Efecto en caja de las patas importadas, por divisa (no es el saldo)."""

    currency: str
    amount: float


class ImportStatementCash(BaseModel):
    """Saldo de efectivo LEIDO del extracto (ancla de conciliacion).

    No se aplica a la caja de la cartera: ``CashBalance`` es una foto por
    divisa del tenant sin cuenta de broker, asi que fijarlo desde un
    extracto pisaria el efectivo de las demas cuentas. Se expone fechado y
    con su fuente para que el usuario ajuste la caja contra una cifra del
    extracto, no contra el efecto de las patas.
    """

    currency: str
    amount: float
    as_of: str | None = None
    source: str


class ImportReconciliation(BaseModel):
    """Resumen de conciliacion de la vista previa: que entraria y que no.

    ``cash`` es el efecto de las patas importadas, NO el saldo del extracto:
    ingresos, retiradas, intereses y comisiones de cuenta se omiten con aviso
    (el ledger no admite deposit/withdrawal), asi que
    ``cash_is_statement_balance`` es siempre False y la nota lo declara en
    vez de fingir un cuadre al centimo contra el extracto. Cuando el
    extracto trae saldo (DEGIRO Estado de cuenta, MyInvestor Movimientos,
    banca espanola ING/Self Bank y Norma 43 de Renta 4) va aparte en
    ``statement_cash`` como ancla fechada, sin aplicarse.
    """

    positions: list[ImportPositionDelta] = []
    cash: list[ImportCashDelta] = []
    statement_cash: list[ImportStatementCash] = []
    date_from: str | None = None
    date_to: str | None = None
    legs: int = 0
    rows_without_leg: int = 0
    cash_is_statement_balance: bool = False
    note: str = (
        "Posiciones y caja son el efecto de las patas importadas, no el saldo "
        "del extracto: los movimientos de efectivo omitidos van en los avisos "
        "y la caja de la cartera se ajusta aparte."
    )


class TransactionImportPreviewResponse(BaseModel):
    success: bool
    total_rows: int
    valid_rows_count: int
    invalid_rows_count: int
    detected_columns: dict[str, str]
    preview_items: list[ParsedTransaction]
    errors: list[RowValidationError]
    warnings: list[RowValidationError] = []
    reconciliation: ImportReconciliation | None = None


# Topes de Transaction (Numeric(20, 6) / Numeric(20, 2)): los mismos que
# POST/PUT /transactions (#2606).
_MAX_NUMERIC_20_6 = Decimal("99999999999999.999999")
_MAX_NUMERIC_20_2 = Decimal("999999999999999999.99")
# Numeric(20, 6): por debajo de medio millonésimo se guarda como 0.
_MIN_STORED_QUANTITY = Decimal("0.0000005")

_CASH_ACTION_LABELS = {
    "dividend": "dividendo",
    "interest": "interés",
    "fee": "comisión",
    "withholding": "retención",
    "cash_misc": "movimiento de caja",
}


def _cash_quantity_error(action: str, quantity: object) -> str:
    """Mismo criterio que POST /transactions: una fila de caja no lleva acciones.

    El importe va en ``price`` y la cantidad es 0 o 1. ``quantity=100,
    price=0.25`` es ambiguo (100 × 0,25 = 25 o un dividendo de 25 mal escrito):
    el informe fiscal y la atribución lo leerían distinto, así que se rechaza.
    """
    label = _CASH_ACTION_LABELS.get(action.lower(), action)
    return (
        f"Movimiento de efectivo ({label}): el importe va en 'price' y la cantidad "
        f"debe ser 0 o 1; {quantity} es ambigua. Corrige la fila."
    )


_ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")
# Letras/cifras separadas por un solo «.», «_» o «-» (BRK.B, BF-B): «.», «-»,
# «A..B» o «AAPL.» no son tickers (mismo criterio que la watchlist, #4067).
_TICKER_SHAPE_RE = re.compile(r"^[A-Z0-9]+(?:[._\-][A-Z0-9]+)*$")


def _is_ticker_shape(value: str) -> bool:
    return len(value) <= 20 and _TICKER_SHAPE_RE.fullmatch(value) is not None


class TransactionImportCommitRequest(BaseModel):
    # Un solo lote atomico para todo lo que la vista previa admite (20.000
    # filas): trocear en lotes de 2.000 dejaba operaciones dentro si un lote
    # posterior fallaba (liston 2026-12-12: atomicidad o nada). El cuerpo
    # sigue acotado por el limite de 10 MB de la API.
    transactions: list[ParsedTransaction] = Field(min_length=1, max_length=20_000)
    source_filename: str | None = None

    @model_validator(mode="after")
    def _amounts_fit_the_ledger(self) -> TransactionImportCommitRequest:
        # El commit recibe las filas del cliente: la vista previa ya rechaza
        # «1e23», pero aquí nadie lo volvía a mirar y un precio imposible, un
        # NaN o un negativo entraban en la cartera (en Postgres, 500).
        for tx in self.transactions:
            for field, value, ceiling in (
                ("cantidad", tx.quantity, _MAX_NUMERIC_20_6),
                ("precio", tx.price, _MAX_NUMERIC_20_6),
                ("comisión", tx.fees, _MAX_NUMERIC_20_2),
            ):
                if not math.isfinite(value) or value < 0 or Decimal(str(value)) > ceiling:
                    raise ValueError(
                        f"Fila {tx.row_number}: {field} fuera de rango ({value}); "
                        "revisa el archivo y vuelve a generar la vista previa"
                    )
            action = tx.action.lower()
            if action not in ("buy", "sell") and Decimal(str(tx.quantity)) not in CASH_UNIT_QUANTITIES:
                raise ValueError(
                    f"Fila {tx.row_number}: {_cash_quantity_error(tx.action, tx.quantity)}"
                )
            if action in ("buy", "sell") and 0 < tx.quantity < float(_MIN_STORED_QUANTITY):
                raise ValueError(
                    f"Fila {tx.row_number}: cantidad demasiado pequeña ({tx.quantity}); "
                    "revisa el archivo y vuelve a generar la vista previa"
                )
            # Ni las reglas de fecha de la vista previa: «1800-01-01» entraba
            # como compra de hace dos siglos.
            try:
                trade_day = date.fromisoformat(tx.date)
            except ValueError:
                raise ValueError(
                    f"Fila {tx.row_number}: fecha no válida ({tx.date!r}); "
                    "revisa el archivo y vuelve a generar la vista previa"
                ) from None
            if trade_day.year < _MIN_TRADE_YEAR:
                raise ValueError(
                    f"Fila {tx.row_number}: la fecha es anterior a {_MIN_TRADE_YEAR} "
                    f"({trade_day.isoformat()}): revisa el año"
                )
            if trade_day > local_today():
                raise ValueError(
                    f"Fila {tx.row_number}: la fecha de operación no puede ser futura ({trade_day.isoformat()})"
                )
            # El ticker tampoco se volvía a mirar: uno de 25 caracteres o con
            # salto de línea llegaba a Company.ticker (String(20)) y en
            # Postgres el commit entero daba 500.
            ticker = tx.ticker.upper()
            if not (_ISIN_RE.fullmatch(ticker) or _is_ticker_shape(ticker)):
                raise ValueError(
                    f"Fila {tx.row_number}: ticker no válido ({tx.ticker!r}); "
                    "revisa el archivo y vuelve a generar la vista previa"
                )
            # Igual con la divisa: «EURO» o «1e30» dejaban la posición sin
            # tipo de cambio para siempre.
            if not is_currency_code(tx.currency):
                raise ValueError(
                    f"Fila {tx.row_number}: divisa no reconocida ({tx.currency!r}); "
                    "revisa el archivo y vuelve a generar la vista previa"
                )
        return self


# Limites duros de ingesta para archivos subidos por el usuario: el parseo es
# en memoria, asi que un archivo sin tope es un vector de denegacion de
# servicio (memoria/CPU). 10 MB sobra para un extracto de broker real (el
# commit admite el mismo lote atomico de 20.000 patas).
MAX_IMPORT_BYTES = 10 * 1024 * 1024
MAX_IMPORT_ROWS = 20_000


def _normalize_header(header: str) -> str:
    """Normaliza nombres de columna (minúsculas, sin acentos ni espacios)."""
    norm = unicodedata.normalize("NFKD", str(header)).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]", "", norm.lower())


_COLUMN_CANDIDATES: list[tuple[str, tuple[str, ...]]] = [
    ("date", ("date", "fecha", "tradedate", "fechaoperacion", "dia", "fechacompra")),
    ("ticker", ("ticker", "simbolo", "symbol", "activo", "instrumento", "isin", "nemotecnico")),
    ("action", ("tipo", "action", "operacion", "type", "side", "direction", "sentido")),
    ("quantity", ("quantity", "cantidad", "shares", "titulos", "volumen", "unidades", "numero")),
    ("price", ("price", "precio", "cotizacion", "coste", "valorunitario", "preciounitario")),
    ("fees", ("fees", "fee", "comision", "comisiones", "gastos", "corretaje")),
    ("currency", ("currency", "moneda", "divisa", "ccy")),
]


def auto_detect_columns(headers: list[str]) -> dict[str, str]:
    """Detecta automáticamente el mapeo de columnas según cabeceras con dos pasadas (exacta y parcial)."""
    mapping: dict[str, str] = {}
    normalized = [_normalize_header(h) for h in headers]
    used_indices: set[int] = set()

    # Pasada 1: coincidencia exacta normalizada
    for target_col, candidates in _COLUMN_CANDIDATES:
        for idx, norm_h in enumerate(normalized):
            if idx in used_indices:
                continue
            if norm_h in candidates:
                mapping[target_col] = headers[idx]
                used_indices.add(idx)
                break

    # Pasada 2: coincidencia de subcadena en cabeceras no asignadas
    for target_col, candidates in _COLUMN_CANDIDATES:
        if target_col in mapping:
            continue
        for idx, norm_h in enumerate(normalized):
            if idx in used_indices:
                continue
            if any(cand in norm_h for cand in candidates):
                mapping[target_col] = headers[idx]
                used_indices.add(idx)
                break

    return mapping


_AMBIGUOUS_GROUP = re.compile(r"^[1-9]\d{0,2}([.,])\d{3}$")


def _bare_number(raw: Any) -> str:
    """Cifra sin signo, paréntesis ni espacios, para decidir el separador."""
    return re.sub(r"[\s\u00a0()+\-\u2212]", "", str(raw or ""))


def detect_decimal_mark(cells: list[str]) -> str | None:
    """Separador decimal del fichero («,» o «.»), o None si no se puede saber.

    Una celda con un solo separador y tres cifras («3,450», «1.234») es
    ambigua; las demás lo delatan: «34,12», «-2,00» o «1.234,56» escriben la
    coma como decimal y «34.12» o «1,234.56» el punto. Si el fichero solo da
    pistas de un lado, ese es su separador; sin pistas o con pistas de los dos
    lados, None (cada celda se lee como siempre).
    """
    comma = point = False
    for raw in cells:
        token = _bare_number(raw)
        if not re.fullmatch(r"\d[\d.,]*", token):
            continue
        if "," in token and "." in token:
            if token.rindex(",") > token.rindex("."):
                comma = True
            else:
                point = True
            continue
        for separator in (",", "."):
            if token.count(separator) == 1 and not _AMBIGUOUS_GROUP.match(token):
                if separator == ",":
                    comma = True
                else:
                    point = True
    if comma != point:
        return "," if comma else "."
    return None


def _parse_decimal(raw: Any, decimal_mark: str | None = None) -> Decimal | None:
    """Parsea un número localizado devolviendo Decimal con su signo.

    ``decimal_mark``: separador decimal del fichero (``detect_decimal_mark``).
    Una celda ambigua («3,450») escrita con ese separador es decimal (3,45),
    no un grupo de miles (3.450): el parser, sin contexto, la lee como miles.
    """
    res = parse_localized_number(raw)
    if res is None:
        return None
    val, _ = res
    ambiguous = _AMBIGUOUS_GROUP.match(_bare_number(raw))
    if decimal_mark is not None and ambiguous and ambiguous.group(1) == decimal_mark:
        # Lectura de miles (3450) -> lectura decimal (3,450): exactamente /1000.
        return val / 1000
    return val


_DMY_LIKE = re.compile(r"^(\d{1,2})[/\-.](\d{1,2})[/\-.]\d{4}$")


def detect_month_first(raw_dates: list[str]) -> bool:
    """True si el fichero escribe las fechas como MM/DD/AAAA (formato americano).

    Basta una fila que solo cabe como mes/día (12/31/2024) para saber el orden
    del fichero entero; si también hay alguna que solo cabe como día/mes, el
    fichero es incoherente y se mantiene el orden español por defecto.
    """
    month_first = day_first = False
    for raw in raw_dates:
        match = _DMY_LIKE.match(str(raw).strip().split("T")[0].split(" ")[0])
        if not match:
            continue
        first, second = int(match.group(1)), int(match.group(2))
        if first > 12 >= second:
            day_first = True
        elif second > 12 >= first:
            month_first = True
    return month_first and not day_first


_MIN_TRADE_YEAR = 1900


def parse_flexible_date(raw_date: Any, *, month_first: bool = False) -> date:
    """Parsea una fecha aceptando formatos estándar españoles e internacionales.

    ``month_first``: el fichero usa MM/DD/AAAA (ver ``detect_month_first``), así
    que una fecha ambigua como 03/04/2024 es el 4 de marzo, no el 3 de abril.
    """
    if isinstance(raw_date, datetime):
        return raw_date.date()
    if isinstance(raw_date, date):
        return raw_date

    date_str = str(raw_date).strip()
    if not date_str:
        raise ValueError("La fecha no puede estar vacía")

    # Si viene con hora ISO
    date_str = date_str.split("T")[0].split(" ")[0].strip()

    formats = [
        "%Y-%m-%d",
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%d.%m.%Y",
        "%Y/%m/%d",
        "%m/%d/%Y",
        "%Y%m%d",
    ]
    if month_first:
        formats = ["%Y-%m-%d", "%m/%d/%Y", "%m-%d-%Y", "%Y/%m/%d", "%Y%m%d"]

    for fmt in formats:
        try:
            parsed = datetime.strptime(date_str, fmt).date()
            if parsed > local_today():
                raise ValueError(f"La fecha de operación no puede ser futura ({parsed.isoformat()})")
            if parsed.year < _MIN_TRADE_YEAR:
                # «0001-01-01» o «0201-03-15» (año mal escrito) no es una
                # operación real: entraba como compra de hace dos mil años.
                raise ValueError(
                    f"La fecha de operación es anterior a {_MIN_TRADE_YEAR} ({parsed.isoformat()}): revisa el año"
                )
            return parsed
        except ValueError as exc:
            if "futura" in str(exc) or "revisa el año" in str(exc):
                raise
            continue

    raise ValueError(f"Formato de fecha irreconocible: '{date_str}'")


_CURRENCY_SYMBOLS = {"€": "EUR", "$": "USD", "US$": "USD", "USD$": "USD", "£": "GBP"}
# Subunidades con minúscula significativa: «GBp» son peniques y en mayúsculas
# («GBP») serían libras, cien veces más (GBX, ZAC e ILA ya son mayúsculas).
_CASE_SENSITIVE_SUBUNITS = {"GBp"}


def normalize_currency_cell(raw: Any) -> str:
    """Código de divisa de la celda: ISO en mayúsculas, «GBp» intacto, «EUR» si vacía.

    Los símbolos habituales («€», «$», «£») se leen como su código; cualquier
    otro texto que no sea un código de tres letras es un error de la fila
    (antes entraba tal cual y ningún tipo de cambio sabía convertirlo).
    """
    text = str(raw or "").strip()
    if not text:
        return "EUR"
    if text in _CASE_SENSITIVE_SUBUNITS:
        return text
    if text.upper() in _CURRENCY_SYMBOLS:
        return _CURRENCY_SYMBOLS[text.upper()]
    if is_currency_code(text):  # ISO 4217 o subunidad: «NaN» o «XYZ» no
        return text.upper()
    raise ValueError(f"Divisa no reconocida: '{text}' (se esperaba un código como EUR, USD o GBp)")


def normalize_action(raw_action: Any) -> str:
    """Normaliza el tipo de acción a buy/sell/dividend/deposit/withdrawal."""
    act = _normalize_header(str(raw_action))
    if act in ("buy", "compra", "c", "b", "comprar", "adquisicion"):
        return "buy"
    if act in ("sell", "venta", "v", "s", "vender"):
        return "sell"
    if act in ("dividend", "dividendo", "div", "cobrodividendo"):
        return "dividend"
    if act in ("deposit", "deposito", "ingreso", "abono"):
        return "deposit"
    if act in ("withdrawal", "retirada", "cargo", "reintegro"):
        return "withdrawal"
    raise ValueError(f"Tipo de operación no reconocido: '{raw_action}' (se esperaba compra, venta o dividendo)")


def _excel_cell_text(value: Any) -> str:
    """Texto de una celda de Excel que el lector localizado lee sin ambigüedad.

    Una celda numérica llega como float, sin separador de miles: ``str`` daría
    «1.234» (que se lee como mil doscientos treinta y cuatro) o «1e-05» (que no
    se lee). Se escribe en decimal fijo y, si queda con la forma ambigua
    «d.ddd», con un cero más («1.2340»), que solo cabe como decimal.
    """
    if value is None:
        return ""
    if isinstance(value, float) and math.isfinite(value):
        text = format(Decimal(repr(value)), "f")
        if _AMBIGUOUS_GROUP.match(_bare_number(text)):
            text += "0"
        return text
    return str(value)


def parse_file_rows(file_bytes: bytes, filename: str = "") -> tuple[list[str], list[list[str]]]:
    """Extrae cabeceras y filas de texto desde CSV o archivo Excel XLSX."""
    filename_lower = filename.lower()

    if filename_lower.endswith((".xlsx", ".xls")):
        # Un XLSX es un ZIP: sin guarda, un archivo pequeno puede expandirse a
        # cientos de MB en memoria (zip bomb). Misma guarda que la ingesta de
        # documentos, aplicada antes de abrir con openpyxl.
        guard_ooxml_zip(file_bytes)
        # Hoja dispersa: el ZIP puede pesar KB y declarar millones de
        # filas/columnas; sin esta guarda iter_rows las recorre en memoria.
        guard_xlsx_dimensions(file_bytes)
        try:
            import openpyxl
            wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True, read_only=True)
            # La pestaña activa puede ser un gráfico (Chartsheet, sin filas) si
            # el libro se guardó con ella seleccionada: entonces se leen las
            # hojas de cálculo en orden y gana la primera con datos.
            active = wb.active
            sheets = [active] if active in wb.worksheets else []
            sheets += [ws for ws in wb.worksheets if ws is not active]
            rows: list[list[str]] = []
            for sheet in sheets:
                for r in sheet.iter_rows(values_only=True):
                    if any(v is not None for v in r):
                        rows.append([_excel_cell_text(v) for v in r])
                if rows:
                    break
        except Exception as exc:
            raise ValueError(f"Error al leer el archivo Excel: {exc}") from exc
        # Fuera del try: el límite de filas y el archivo vacío llegan con su
        # propio mensaje, no envueltos en «Error al leer el archivo Excel».
        if not rows:
            raise ValueError("El archivo Excel no contiene filas con datos")
        headers = rows[0]
        data_rows = rows[1:]
        if len(data_rows) > MAX_IMPORT_ROWS:
            raise ValueError(
                f"El archivo supera el máximo de {MAX_IMPORT_ROWS} filas; divídelo en varios lotes"
            )
        return headers, data_rows

    try:
        # «Texto Unicode» de Excel: UTF-16 con BOM (en Latin-1 salían bytes
        # nulos y el lector CSV reventaba).
        if file_bytes.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            text = file_bytes.decode("utf-16")
        else:
            text = file_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = file_bytes.decode("latin-1")
        except Exception as exc:
            raise ValueError("No se pudo decodificar el archivo como texto (se esperaba UTF-8 o Latin-1)") from exc

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        raise ValueError("El archivo CSV está vacío")

    # La cabecera es la primera línea con texto: una fila vaciada en Excel
    # («;;;» o «,,,») antes de ella no decide el separador.
    first_line = next((line for line in lines if re.search(r"\w", line)), lines[0])
    delimiter = ","
    if first_line.count(";") > first_line.count(","):
        delimiter = ";"
    elif first_line.count("\t") > first_line.count(","):
        delimiter = "\t"

    # newline="": el lector CSV parte bien las filas acabadas en \r a secas
    # («CSV (Macintosh)» de Excel para Mac); sin él lanzaba csv.Error.
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    try:
        all_rows = list(reader)
    except csv.Error as exc:
        # csv.Error no es ValueError: sin esto la ruta respondía 500.
        raise ValueError(
            "El archivo CSV está mal formado y no se puede leer; guárdalo de nuevo como CSV (UTF-8)"
        ) from exc
    # Líneas en blanco (o filas vaciadas) antes de la cabecera: la cabecera
    # es el primer registro con contenido, no una línea vacía.
    all_rows = [row for row in all_rows if any(c.strip() for c in row)]
    if not all_rows:
        raise ValueError("El archivo CSV no contiene registros válidos")

    headers = [h.strip() for h in all_rows[0]]
    data_rows = [[cell.strip() for cell in row] for row in all_rows[1:]]
    if len(data_rows) > MAX_IMPORT_ROWS:
        raise ValueError(
            f"El archivo supera el máximo de {MAX_IMPORT_ROWS} filas; divídelo en varios lotes"
        )
    return headers, data_rows


def _reconcile(response: TransactionImportPreviewResponse) -> TransactionImportPreviewResponse:
    """Adjunta el resumen de conciliacion calculado desde las patas."""
    positions: dict[tuple[str, str], list] = {}
    cash: dict[str, Decimal] = {}
    for tx in response.preview_items:
        action = tx.action.lower()
        qty, price, fees = Decimal(str(tx.quantity)), Decimal(str(tx.price)), Decimal(str(tx.fees))
        if action in ("buy", "sell"):
            key = (tx.ticker.upper(), tx.currency.upper())
            entry = positions.setdefault(key, [Decimal(0), 0])
            entry[0] += qty if action == "buy" else -qty
            entry[1] += 1
            delta = -(qty * price + fees) if action == "buy" else qty * price - fees
        elif action in ("dividend", "interest", "cash_misc"):
            delta = price
        elif action in ("withholding", "fee"):
            delta = -price
        else:
            continue
        cash[tx.currency.upper()] = cash.get(tx.currency.upper(), Decimal(0)) + delta
    dates = sorted(tx.date for tx in response.preview_items)
    rows_with_leg = {tx.row_number for tx in response.preview_items}
    # El parser puede dejar el saldo leido del extracto en una conciliacion
    # previa: se conserva, el resto se calcula desde las patas.
    statement_cash = (
        response.reconciliation.statement_cash if response.reconciliation else []
    )
    response.reconciliation = ImportReconciliation(
        statement_cash=statement_cash,
        positions=[
            ImportPositionDelta(
                ticker=ticker, currency=ccy,
                quantity_delta=float(delta), legs=legs,
            )
            for (ticker, ccy), (delta, legs) in sorted(positions.items())
        ],
        cash=[
            ImportCashDelta(currency=ccy, amount=float(amount.quantize(Decimal("0.01"))))
            for ccy, amount in sorted(cash.items())
        ],
        date_from=dates[0] if dates else None,
        date_to=dates[-1] if dates else None,
        legs=len(response.preview_items),
        rows_without_leg=max(
            response.total_rows - len(rows_with_leg) - response.invalid_rows_count, 0
        ),
    )
    return response


class TransactionImportService:
    """Gestiona la validación y confirmación de transacciones importadas."""

    def preview_import(
        self,
        file_bytes: bytes,
        filename: str = "",
        custom_mapping: dict[str, str] | None = None,
    ) -> TransactionImportPreviewResponse:
        """Parsea el archivo, valida cada registro y genera el informe previo de errores."""
        # Export de broker que es una tabla HTML con extension .xls
        # (MyInvestor/Inversis): no es un libro Excel ni CSV.
        if not custom_mapping:
            from app.services.broker_import import preview_html_broker
            from app.services.broker_import.html_table import looks_like_html
            from app.services.broker_import.spanish_banks import (
                looks_like_norma43,
                preview_norma43,
            )

            # Norma 43 (Renta 4 y banca espanola): texto de ancho fijo .TXT,
            # sin cabeceras; se reconoce por sus registros 11/22/23/33/88.
            if looks_like_norma43(file_bytes):
                return _reconcile(preview_norma43(file_bytes))

            if looks_like_html(file_bytes):
                return _reconcile(preview_html_broker(file_bytes))

            # xlsx de XTB: el libro trae varias hojas, la de operaciones de
            # efectivo se busca por sus cabeceras. Si no es XTB, sigue el
            # flujo generico.
            if file_bytes.startswith(b"PK"):
                from app.services.broker_import.xtb import preview_xtb_workbook

                xtb = preview_xtb_workbook(file_bytes)
                if xtb is not None:
                    return _reconcile(xtb)

        headers, data_rows = parse_file_rows(file_bytes, filename)

        # Extracto de un broker conocido (por cabeceras, no por nombre de
        # fichero): parser propio. Un mapeo manual del usuario lo desactiva.
        if not custom_mapping:
            from app.services.broker_import import detect_broker_parser

            broker = detect_broker_parser(headers)
            if broker is None:
                # Extractos con filas previas a la tabla (ING trae los datos
                # de la cuenta antes de F. VALOR/.../SALDO): la cabecera real
                # puede estar unas filas mas abajo. Solo se desplaza si un
                # parser de broker reconoce esa fila; las filas previas se
                # dejan como huecos para que el numero de fila siga siendo
                # el del fichero.
                for offset, candidate in enumerate(data_rows[:15], start=1):
                    broker = detect_broker_parser(candidate)
                    if broker is not None:
                        headers = candidate
                        data_rows = [[]] * offset + data_rows[offset:]
                        break
            if broker is not None:
                return _reconcile(broker.parse(headers, data_rows))

        detected_mapping = auto_detect_columns(headers)
        if custom_mapping:
            detected_mapping.update(custom_mapping)

        required_fields = ["ticker", "date", "quantity", "price"]
        errors: list[RowValidationError] = []

        missing_fields = [f for f in required_fields if f not in detected_mapping]
        if missing_fields:
            for mf in missing_fields:
                errors.append(
                    RowValidationError(
                        row_number=0,
                        field=mf,
                        message=f"No se encontró la columna obligatoria '{mf}' en la cabecera",
                    )
                )
            return TransactionImportPreviewResponse(
                success=False,
                total_rows=len(data_rows),
                valid_rows_count=0,
                invalid_rows_count=len(data_rows),
                detected_columns=detected_mapping,
                preview_items=[],
                errors=errors,
            )

        # Con dos columnas del mismo nombre gana la PRIMERA, la misma que eligió
        # auto_detect_columns (un dict por comprensión se quedaba con la última).
        header_indices: dict[str, int] = {}
        for i, h in enumerate(headers):
            header_indices.setdefault(h, i)
        col_indices = {k: header_indices.get(v, -1) for k, v in detected_mapping.items()}

        preview_items: list[ParsedTransaction] = []
        warnings: list[RowValidationError] = []
        # Si el archivo tiene columna de acción, una celda vacía no puede
        # asumirse "compra" (una venta importada como compra corrompe la cartera).
        # Sin columna de acción en absoluto sí se asume compra (fichero simple de compras).
        action_column_mapped = "action" in detected_mapping
        # Columna ISIN explícita: el ISIN no es un ticker; hay que resolverlo a
        # la empresa registrada o rechazar la fila (nunca crear un ticker falso).
        ticker_header = detected_mapping.get("ticker", "")
        ticker_is_isin = _normalize_header(ticker_header) == "isin"
        seen_row_keys: dict[tuple, int] = {}
        date_idx = col_indices.get("date", -1)
        month_first = detect_month_first(
            [row[date_idx] for row in data_rows if 0 <= date_idx < len(row)]
        )
        number_cells = [
            row[col_indices[key]]
            for key in ("quantity", "price", "fees")
            for row in data_rows
            if 0 <= col_indices.get(key, -1) < len(row)
        ]
        decimal_mark = detect_decimal_mark(number_cells)

        for row_idx, row in enumerate(data_rows, start=2):
            row_has_error = False

            def get_val(key: str) -> str:
                idx = col_indices.get(key, -1)
                if 0 <= idx < len(row):
                    return row[idx].strip()
                return ""

            # Ingresos y retiradas de efectivo no son operaciones de cartera: el
            # ledger no los admite y confirmar el lote fallaría entero. Se
            # avisan y se omiten (antes la vista previa los daba por buenos).
            try:
                cash_action = normalize_action(get_val("action")) if get_val("action") else ""
            except ValueError:
                cash_action = ""
            if cash_action in ("deposit", "withdrawal"):
                label = "ingreso" if cash_action == "deposit" else "retirada"
                warnings.append(
                    RowValidationError(
                        row_number=row_idx,
                        field="action",
                        message=f"Movimiento de efectivo ({label}): no es una operación de cartera y se omite",
                        raw_value=get_val("action"),
                    )
                )
                continue

            # Ticker
            ticker_raw = get_val("ticker").upper()
            if not ticker_raw:
                errors.append(RowValidationError(row_number=row_idx, field="ticker", message="El ticker es obligatorio"))
                row_has_error = True
            elif ticker_is_isin:
                if not re.match(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$", ticker_raw):
                    errors.append(RowValidationError(row_number=row_idx, field="ticker", message="Formato de ISIN no válido", raw_value=ticker_raw))
                    row_has_error = True
                else:
                    warnings.append(
                        RowValidationError(
                            row_number=row_idx,
                            field="ticker",
                            message="La columna es ISIN: se resolverá al ticker registrado al importar (si no existe, la fila fallará)",
                            raw_value=ticker_raw,
                        )
                    )
            elif not _is_ticker_shape(ticker_raw):
                errors.append(RowValidationError(row_number=row_idx, field="ticker", message="Formato de ticker no válido", raw_value=ticker_raw))
                row_has_error = True

            # Fecha
            date_raw = get_val("date")
            parsed_date_str = ""
            try:
                dt = parse_flexible_date(date_raw, month_first=month_first)
                parsed_date_str = dt.isoformat()
                # Día <= 12 con formato DD/MM: ambiguo con MM/DD americano; se avisa.
                if not month_first and dt.day <= 12 and re.match(r"^\d{1,2}[/\-]\d{1,2}[/\-]\d{4}$", date_raw.strip()):
                    warnings.append(
                        RowValidationError(
                            row_number=row_idx,
                            field="date",
                            message=f"Fecha ambigua '{date_raw.strip()}': se interpreta como día/mes/año ({dt.isoformat()})",
                            raw_value=date_raw,
                        )
                    )
            except ValueError as exc:
                errors.append(RowValidationError(row_number=row_idx, field="date", message=str(exc), raw_value=date_raw))
                row_has_error = True

            # Acción
            action_raw = get_val("action")
            parsed_action = "buy"
            if action_raw:
                try:
                    parsed_action = normalize_action(action_raw)
                except ValueError as exc:
                    errors.append(RowValidationError(row_number=row_idx, field="action", message=str(exc), raw_value=action_raw))
                    row_has_error = True
            elif action_column_mapped:
                errors.append(RowValidationError(row_number=row_idx, field="action", message="La acción está vacía (se esperaba compra, venta o dividendo)"))
                row_has_error = True

            # Cantidad
            qty_raw = get_val("quantity")
            qty_num = 0.0
            parsed_qty = _parse_decimal(qty_raw, decimal_mark)
            if parsed_qty is None:
                errors.append(RowValidationError(row_number=row_idx, field="quantity", message="Cantidad no numérica o ausente", raw_value=qty_raw))
                row_has_error = True
            elif parsed_action not in ("buy", "sell") and parsed_qty not in CASH_UNIT_QUANTITIES:
                errors.append(
                    RowValidationError(
                        row_number=row_idx,
                        field="quantity",
                        message=_cash_quantity_error(parsed_action, parsed_qty),
                        raw_value=qty_raw,
                    )
                )
                row_has_error = True
            elif parsed_qty <= 0 and parsed_action in ("buy", "sell"):
                errors.append(RowValidationError(row_number=row_idx, field="quantity", message="La cantidad debe ser mayor que cero", raw_value=qty_raw))
                row_has_error = True
            elif abs(parsed_qty) > _MAX_NUMERIC_20_6:
                # Mismo tope que el commit: sin él la vista previa daba la fila
                # por buena y el commit rechazaba el lote entero después.
                errors.append(RowValidationError(row_number=row_idx, field="quantity", message="Cantidad fuera de rango", raw_value=qty_raw))
                row_has_error = True
            elif parsed_action in ("buy", "sell") and parsed_qty < _MIN_STORED_QUANTITY:
                # La columna guarda 6 decimales: «0,0000001» quedaba como una
                # compra de 0 acciones.
                errors.append(RowValidationError(row_number=row_idx, field="quantity", message="La cantidad es demasiado pequeña (mínimo 0,000001)", raw_value=qty_raw))
                row_has_error = True
            else:
                qty_num = float(parsed_qty)

            # Precio
            price_raw = get_val("price")
            price_num = 0.0
            parsed_price = _parse_decimal(price_raw, decimal_mark)
            if parsed_price is None:
                errors.append(RowValidationError(row_number=row_idx, field="price", message="Precio no numérico o ausente", raw_value=price_raw))
                row_has_error = True
            elif parsed_price < 0:
                errors.append(RowValidationError(row_number=row_idx, field="price", message="El precio no puede ser negativo", raw_value=price_raw))
                row_has_error = True
            elif parsed_price > _MAX_NUMERIC_20_6:
                errors.append(RowValidationError(row_number=row_idx, field="price", message="Precio fuera de rango", raw_value=price_raw))
                row_has_error = True
            elif parsed_price == 0 and parsed_action == "buy":
                # Una compra a 0 dejaría la posición con coste 0 y toda la
                # venta futura como ganancia: casi siempre es un precio vacío.
                errors.append(RowValidationError(row_number=row_idx, field="price", message="El precio de una compra debe ser mayor que cero", raw_value=price_raw))
                row_has_error = True
            else:
                price_num = float(parsed_price)

            # Comisiones
            fees_raw = get_val("fees")
            fees_num = 0.0
            if fees_raw:
                pf = _parse_decimal(fees_raw, decimal_mark)
                if pf is None:
                    # Una comisión ilegible no puede pasar a 0 en silencio: el
                    # coste de adquisición quedaría por debajo del real.
                    errors.append(RowValidationError(row_number=row_idx, field="fees", message="Comisión no numérica", raw_value=fees_raw))
                    row_has_error = True
                elif abs(pf) > _MAX_NUMERIC_20_2:
                    errors.append(RowValidationError(row_number=row_idx, field="fees", message="Comisión fuera de rango", raw_value=fees_raw))
                    row_has_error = True
                else:
                    # Los brokers (p. ej. DEGIRO) exportan los costes en negativo
                    # ("-2,00"): una comisión siempre es un coste, nunca un abono.
                    fees_num = float(abs(pf))

            # Divisa
            currency_raw = "EUR"
            try:
                currency_raw = normalize_currency_cell(get_val("currency"))
            except ValueError as exc:
                errors.append(RowValidationError(row_number=row_idx, field="currency", message=str(exc), raw_value=get_val("currency")))
                row_has_error = True

            if not row_has_error:
                row_key = (ticker_raw, parsed_date_str, parsed_action, qty_num, price_num, fees_num, currency_raw)
                if row_key in seen_row_keys:
                    warnings.append(
                        RowValidationError(
                            row_number=row_idx,
                            field="row",
                            message=f"Fila duplicada: idéntica a la fila {seen_row_keys[row_key]} del propio archivo",
                            raw_value=ticker_raw,
                        )
                    )
                else:
                    seen_row_keys[row_key] = row_idx
                preview_items.append(
                    ParsedTransaction(
                        row_number=row_idx,
                        ticker=ticker_raw,
                        date=parsed_date_str,
                        action=parsed_action,
                        quantity=qty_num,
                        price=price_num,
                        fees=fees_num,
                        currency=currency_raw,
                    )
                )

        invalid_count = len({e.row_number for e in errors if e.row_number > 0})
        return _reconcile(TransactionImportPreviewResponse(
            success=len(errors) == 0,
            total_rows=len(data_rows),
            valid_rows_count=len(preview_items),
            invalid_rows_count=invalid_count,
            detected_columns=detected_mapping,
            preview_items=preview_items,
            errors=errors,
            warnings=warnings,
        ))

    def commit_import(
        self,
        db: Session,
        transactions: list[ParsedTransaction],
        source_filename: str | None = None,
    ) -> dict[str, Any]:
        """Inserta atómicamente las transacciones validadas, omitiendo duplicados exactos.

        Duplicados: si la pata trae ``external_ref`` (id de operacion del
        broker), su identidad es (external_ref, accion, empresa) con numero de
        ocurrencia: dos operaciones identicas con distinto id son dos, y la
        misma operacion reimportada con la comision redondeada distinto sigue
        siendo la misma. Sin external_ref, la identidad es la economica (misma
        empresa, fecha, acción, cantidad, precio, comisión y divisa). En ambos
        casos la pata ya registrada se omite y se cuenta en
        ``duplicates_skipped``. Las patas importadas antes de existir
        external_ref (huella economica) tambien bloquean su reimportacion. La identidad NO depende del número de
        fila, del orden del fichero ni del lote: reimportar el mismo CSV con una
        fila añadida delante no duplica las operaciones ya importadas. Dos patas
        idénticas de un mismo fichero siguen siendo dos (ocurrencia 1 y 2).
        Procedencia: ``row_number`` solo se usa en el mensaje; cada pata lleva lote
        de importación y nombre de fichero.
        """
        if not transactions:
            raise ValueError("No hay transacciones para importar")

        service = PortfolioLedgerService()
        inserted_count = 0
        duplicates_skipped = 0
        # Empresas que el lote inserta de verdad (no duplicadas): la ruta las
        # usa para el cableado post-import (semilla de fundamentales, backfill
        # de precios, tesis, diario), igual que el alta manual y el import
        # IBKR. Sin esto, importar por CSV dejaba la posición huérfana de
        # precios históricos, fundamentales y tesis hasta los barridos.
        inserted_buy_company_ids: set[int] = set()
        inserted_trade_company_ids: set[int] = set()
        inserted_tickers: dict[int, str] = {}
        # Lote estable: huella del CONTENIDO del fichero (no aleatoria), sin el
        # número de fila y sin depender del orden. Solo identifica la procedencia:
        # la deduplicación de abajo NO usa el lote, así que una fila añadida que
        # cambia el lote no duplica las operaciones que ya estaban.
        canonical = "\n".join(sorted(
            f"{t.ticker.upper()}|{t.date}|{t.action.lower()}|{t.quantity}|{t.price}|{t.fees}|{t.currency.upper()}|{t.notes or ''}|{t.external_ref or ''}"
            for t in transactions
        ))
        import_batch = f"csv-{hashlib.sha256(canonical.encode()).hexdigest()[:12]}"

        def _core_fingerprint(company_id: int, tx: ParsedTransaction) -> tuple:
            """Huella económica de la pata (sin cartera): qué operación es.

            La huella sola NO prueba identidad: dos compras reales idénticas el
            mismo día comparten huella. La identidad importada es
            (huella, nº de ocurrencia), independiente del lote y de la fila.
            """
            return (
                company_id,
                date.fromisoformat(tx.date),
                tx.action.lower(),
                Decimal(str(tx.quantity)),
                Decimal(str(tx.price)),
                Decimal(str(tx.fees)),
                tx.currency.upper(),
            )

        def _economic_digest(fp: tuple) -> str:
            return hashlib.sha256(repr(fp).encode()).hexdigest()[:16]

        def _ref_digest(tx: ParsedTransaction, company_id: int) -> str | None:
            if not tx.external_ref:
                return None
            # Compra/venta: fecha+cantidad+precio+divisa distinguen parciales
            # DEGIRO (mismo ID Orden): un parcial nuevo en extracto posterior
            # entra. Sin comision (redondeo). Caja: ref+accion.
            if tx.action.lower() in ("buy", "sell"):
                key = (tx.external_ref, tx.action.lower(), company_id, tx.date,
                       Decimal(str(tx.quantity)), Decimal(str(tx.price)), tx.currency.upper())
            else:
                key = (tx.external_ref, tx.action.lower(), company_id)
            return hashlib.sha256(repr(key).encode()).hexdigest()[:16]

        # Los ids antiguos eran csv-{lote}-{huella}-{k}; los nuevos son
        # csv-{huella}-{k}. El LIKE «csv-%{huella}-%» reconoce ambos para que
        # reimportar un fichero ya importado antes de este cambio no lo duplique.
        def _identity_pattern(digest: str) -> str:
            return f"csv-%{digest}-%"

        def _legs_in_portfolio(digest: str, portfolio_id: int | None) -> int:
            return db.scalar(
                select(func.count(Transaction.id)).where(
                    Transaction.portfolio_id == portfolio_id,
                    Transaction.external_id.like(_identity_pattern(digest)),
                    *tenant_filters(db, Transaction),
                )
            ) or 0

        last_occurrence: dict[str, int] = {}

        def _next_leg_id(digest: str) -> str:
            # La unicidad es por tenant, no por cartera. Borrar la primera de
            # dos patas deja vivo el sufijo 2: contar filas + 1 lo repetiría.
            # Lee una vez por huella y reserva en memoria las altas de este lote.
            if digest not in last_occurrence:
                last = 0
                for external_id in db.scalars(
                    select(Transaction.external_id).where(
                        Transaction.external_id.like(_identity_pattern(digest)),
                        *tenant_filters(db, Transaction),
                    )
                ):
                    suffix = (external_id or "").rsplit("-", 1)[-1]
                    if suffix.isdecimal():
                        last = max(last, int(suffix))
                last_occurrence[digest] = last
            last_occurrence[digest] += 1
            return f"csv-{digest}-{last_occurrence[digest]}"

        seen_in_file: dict[tuple, int] = {}
        seen_primary: dict[str, int] = {}

        # Orden cronológico: una venta anterior a una compra listada después no
        # debe fallar por sobreventa. Mismo día: compras antes que ventas.
        def _chronological(tx: ParsedTransaction) -> tuple:
            action_rank = 0 if tx.action.lower() in ("buy", "deposit") else 1 if tx.action.lower() in ("sell", "withdrawal") else 2
            return (date.fromisoformat(tx.date), action_rank, tx.row_number)

        try:
            target_portfolio = service.fx.ensure_portfolio(db)
            for tx in sorted(transactions, key=_chronological):
                if re.match(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$", tx.ticker.upper()):
                    # Un ISIN no es un ticker: se resuelve a la empresa registrada.
                    company = db.scalar(select(Company).where(Company.isin == tx.ticker.upper()).limit(1))
                    if company is None and tx.name and tx.name.strip():
                        # Extracto de broker: ISIN + nombre identifican el valor
                        # sin inventar nada. Antes la vista previa daba la fila
                        # por buena y el commit tumbaba el lote entero (atomico)
                        # si el ISIN no estaba registrado: el primer import de
                        # DEGIRO/MyInvestor/TR no entraba. Se registra con el
                        # ISIN como ticker provisional y el nombre del extracto;
                        # la posicion queda visible y conciliable, y si luego se
                        # registra el ticker real con ese ISIN habra que fusionar.
                        isin = tx.ticker.upper()
                        company = db.scalar(select(Company).where(Company.ticker == isin))
                        if company is None:
                            company = Company(
                                ticker=isin,
                                name=tx.name.strip()[:200],
                                exchange="UNKNOWN",
                                currency=tx.currency.upper(),
                                isin=isin,
                                sector="Unknown",
                                industry="Unknown",
                                company_type="imported_holding",
                                valuation_model="unassigned",
                                special_sources=["broker_import"],
                                special_risks=[],
                                factor_tags=[],
                            )
                            db.add(company)
                            db.flush()
                    if company is None:
                        raise ValueError(
                            f"ISIN {tx.ticker} sin empresa registrada (fila {tx.row_number}): "
                            "importa primero por ticker o registra la empresa con su ISIN"
                        )
                else:
                    # Ticker: la empresa se crea si no existe, para que la pata tenga
                    # identidad estable desde la PRIMERA importación (si no, reimportar
                    # el mismo fichero duplicaría las patas de empresas nuevas).
                    company = service.ensure_company(db, tx.ticker)
                fp = _core_fingerprint(company.id, tx)
                seen_in_file[fp] = seen_in_file.get(fp, 0) + 1
                digest = _ref_digest(tx, company.id) or _economic_digest(fp)
                seen_primary[digest] = seen_primary.get(digest, 0) + 1
                # Omite la ocurrencia k solo si ESTA cartera ya tiene k patas con
                # la misma identidad económica: dos compras idénticas legítimas
                # importan las dos, reimportar el mismo fichero no duplica (aunque
                # cambien los números de fila o se añada una fila), y la misma pata
                # en otra cartera del tenant no bloquea la importación en esta.
                if _legs_in_portfolio(digest, target_portfolio.id) >= seen_primary[digest]:
                    duplicates_skipped += 1
                    continue
                # Pata heredada (importada sin external_ref, huella economica):
                # reimportar hoy el mismo extracto no la duplica. El precio es
                # que una operacion identica legitima posterior a una heredada
                # tampoco entra: sin id en el registro viejo no se distinguen.
                if tx.external_ref and _legs_in_portfolio(
                    _economic_digest(fp), target_portfolio.id
                ) >= seen_in_file[fp]:
                    duplicates_skipped += 1
                    continue
                leg_id = _next_leg_id(digest)
                origin = f"Importación masiva ({source_filename}, fila {tx.row_number})" if source_filename else f"Importación masiva (fila {tx.row_number})"
                service.create_transaction(
                    db,
                    ticker=company.ticker if company else tx.ticker,
                    action=tx.action,
                    quantity=Decimal(str(tx.quantity)),
                    price=Decimal(str(tx.price)),
                    trade_date=date.fromisoformat(tx.date),
                    fees=Decimal(str(tx.fees)),
                    currency=tx.currency,
                    notes=f"{tx.notes + ' · ' if tx.notes else ''}{origin} · lote {import_batch}",
                    external_id=leg_id,
                )
                inserted_count += 1
                if tx.action.lower() in ("buy", "sell"):
                    inserted_trade_company_ids.add(company.id)
                    inserted_tickers[company.id] = company.ticker
                if tx.action.lower() == "buy":
                    inserted_buy_company_ids.add(company.id)

            record_audit_event(
                db=db,
                action="IMPORT_BATCH",
                resource_type="transactions",
                after_state={
                    "count": inserted_count,
                    "duplicates_skipped": duplicates_skipped,
                    "import_batch": import_batch,
                    "source_filename": source_filename,
                    "tickers": list({t.ticker for t in transactions}),
                },
            )
            db.commit()
            message = f"Se han importado exitosamente {inserted_count} transacciones"
            if duplicates_skipped:
                message += f" ({duplicates_skipped} duplicada(s) omitida(s))"
            return {
                "success": True,
                "message": message,
                "imported_count": inserted_count,
                "duplicates_skipped": duplicates_skipped,
                "import_batch": import_batch,
                # Internas para el cableado post-import de la ruta; la ruta
                # las retira antes de responder (contrato de 5 claves).
                "inserted_buy_company_ids": sorted(inserted_buy_company_ids),
                "inserted_trade_company_ids": sorted(inserted_trade_company_ids),
                "inserted_tickers": [
                    inserted_tickers[cid] for cid in sorted(inserted_tickers)
                ],
            }
        except PortfolioOversellError as exc:
            db.rollback()
            raise ValueError(f"Error de sobreventa en cartera durante la importación: {exc}") from exc
        except Exception:
            db.rollback()
            raise
