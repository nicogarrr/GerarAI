from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import unicodedata
from collections import Counter
from contextvars import ContextVar
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from xml.etree import ElementTree  # nosec B314  # stdlib solo para tipos (Element) y ParseError: defusedxml no los exporta; el parseo usa defusedxml

from defusedxml import ElementTree as DefusedElementTree
from defusedxml.common import EntitiesForbidden

# XML externo (Flex Query subido por el usuario o servicio web de IBKR):
# defusedxml rechaza entidades/DTDs (billion laughs) antes de expandirlas.
# Solo se usa para PARSEAR; los constructores (Element, SubElement) siguen en
# el stdlib porque defusedxml no los exporta (_merge_lot_rows construye la
# fila resumen con xml.etree.ElementTree.Element).
_XML_ENTITIES_MSG = (
    "El XML declara entidades (DOCTYPE): no es un Flex Query exportado por IBKR. "
    "Descarga el fichero de nuevo desde IBKR sin editarlo."
)

from sqlalchemy import func, select, text, union_all
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.tenancy import session_tenant_id, tenant_filters
from app.models import CashBalance, Company, FxConversion, IbkrRawRow, Position, Transaction
from app.services.number_parsing import parse_localized_number
from app.services.portfolio_fx_service import MAX_FX_AGE_DAYS, PortfolioFXService, currency_key
from app.services.portfolio_ledger_service import PortfolioLedgerService
from app.valuation.currency import MINOR_UNITS, SUFFIX_QUOTE_UNIT, canonical_currency_code


class IBKRImportError(ValueError):
    """Fichero IBKR inválido: mensaje accionable en español."""


class IBKRPnlNotReadyError(IBKRImportError):
    """IBKR genero el informe antes de tener disponible su PyG."""


_PNL_NOT_READY_MESSAGE = (
    "IBKR todavia no ha preparado la PyG de este informe. "
    "No se ha importado: se conserva la cartera anterior. "
    "Vuelve a descargarlo cuando IBKR lo regenere."
)


def _is_number(value: str | None) -> bool:
    if value in (None, ""):
        return False
    return parse_localized_number(value) is not None


_MAX_NUMERIC_20_6 = Decimal("99999999999999.999999")
_MAX_NUMERIC_20_2 = Decimal("999999999999999999.99")


def _exceeds(value: str, ceiling: Decimal) -> bool:
    """El valor (ya comprobado como número) no cabe en la columna."""
    parsed = parse_localized_number(value)
    return parsed is not None and abs(parsed[0]) > ceiling


_SCIENTIFIC = re.compile(r"^[+-]?\d+(?:[.,]\d+)?[eE][+-]?\d+$")


def _nan_reason(value: str | None) -> str:
    """Por qué un valor no se lee como número, en palabras del usuario.

    «1E+23» es como Excel guarda las cifras muy largas: decir «no es un
    número» despistaba (el valor sí es un número, solo que escrito así).
    """
    if value is not None and _SCIENTIFIC.match(str(value).strip()):
        return "está en notación científica (Excel la usa con cifras muy largas): escribe la cifra completa"
    return "no es un número"


def _flex_amount_errors(where: str, checks: tuple[tuple[str, str | None, Decimal], ...]) -> list[str]:
    """Importes del Flex que son número pero no caben en su columna.

    Mismos topes que POST /transactions (#2606) y el CSV (#4044): un valor
    así hacía fallar el INSERT en Postgres (500) y se perdía el fichero entero.
    """
    return [
        f"{where}: {word} '{raw}' es demasiado grande. Esa fila se omite; revísala a mano."
        for word, raw, ceiling in checks
        if raw is not None and _is_number(raw) and _exceeds(raw, ceiling)
    ]


def _flex_trade_amount_errors(where: str, element: ElementTree.Element) -> list[str]:
    errors = _flex_amount_errors(
        where,
        (
            ("la cantidad", _attr(element, "quantity", "shares"), _MAX_NUMERIC_20_6),
            ("el precio", _attr(element, "tradePrice", "price"), _MAX_NUMERIC_20_6),
        ),
    )
    raw_fee = _attr(element, "ibCommission", "commission", "fees")
    if raw_fee not in (None, "") and (not _is_number(raw_fee) or _exceeds(raw_fee, _MAX_NUMERIC_20_2)):
        # Antes _decimal lanzaba y se rechazaba el fichero completo.
        errors.append(
            f"{where}: la comisión '{raw_fee}' no es un importe válido. Esa operación se omite; revísala a mano."
        )
    return errors


def _flex_position_amount_errors(where: str, element: ElementTree.Element) -> list[str]:
    return _flex_amount_errors(
        where,
        (
            ("la cantidad", _attr(element, "position", "quantity"), _MAX_NUMERIC_20_6),
            ("el precio", _attr(element, "markPrice", "marketPrice", "price"), _MAX_NUMERIC_20_6),
            ("el valor", _attr(element, "positionValue", "marketValue"), _MAX_NUMERIC_20_2),
            ("el coste", _attr(element, "costBasisPrice", "costPrice", "avgPrice"), _MAX_NUMERIC_20_6),
        ),
    )


_MAX_NUMERIC_10_6 = Decimal("9999.999999")


def _flex_secondary_errors(
    where: str,
    element: ElementTree.Element,
    checks: tuple[tuple[str, tuple[str, ...], Decimal], ...],
    skipped: str,
) -> list[str]:
    """Atributos secundarios del Flex que no son número o no caben.

    ``fifoPnlUnrealized``, ``settledCash`` e ``interestRate`` pasaban directos a
    ``_decimal``: ``validate_flex_xml`` daba el fichero por bueno y la
    importación lanzaba (se perdía el fichero entero, también al sincronizar);
    uno que no cabe en su columna llegaba al INSERT (500 en Postgres).
    Ahora solo se omite esa fila, como con #4062.
    """
    errors: list[str] = []
    for word, names, ceiling in checks:
        raw = _attr(element, *names)
        if raw is None:
            continue
        if not _is_number(raw):
            errors.append(f"{where}: {word} '{raw}' {_nan_reason(raw)}. {skipped}; corrige el valor o excluye la fila.")
        elif _exceeds(raw, ceiling):
            errors.append(f"{where}: {word} '{raw}' es demasiado grande. {skipped}; revísala a mano.")
    return errors


def _flex_position_pnl_errors(where: str, element: ElementTree.Element) -> list[str]:
    return _flex_secondary_errors(
        where,
        element,
        (("la plusvalía latente", ("fifoPnlUnrealized", "unrealizedPnl"), _MAX_NUMERIC_20_2),),
        "Esa posición se omite",
    )


def _flex_cash_extra_errors(where: str, element: ElementTree.Element) -> list[str]:
    return _flex_secondary_errors(
        where,
        element,
        (
            ("el saldo liquidado", ("settledCash", "endingSettledCash"), _MAX_NUMERIC_20_2),
            ("el tipo de interés", ("interestRate",), _MAX_NUMERIC_10_6),
        ),
        "Ese saldo se omite",
    )


_MAX_SYMBOL_LENGTH = 20  # Company.ticker es String(20)
_SYMBOL_ROW_TAGS = frozenset({"OpenPosition", "Trade", "CashTransaction"})


def _symbol_problem(symbol: str | None) -> str | None:
    """Por qué un símbolo no puede ser el ticker de una ficha (o None si vale).

    Uno de más de 20 caracteres o con un NUL hacía fallar el INSERT de la ficha
    en Postgres (500: se perdía el fichero entero); uno con salto de línea o sin
    letras ni cifras («.») creaba una ficha basura. «BRK B» sigue valiendo.
    """
    if not symbol:
        return None
    if any(unicodedata.category(char) in {"Cc", "Zl", "Zp"} for char in symbol):
        return "lleva saltos de línea o caracteres de control"
    if len(symbol.strip()) > _MAX_SYMBOL_LENGTH:
        return f"tiene más de {_MAX_SYMBOL_LENGTH} caracteres"
    if not any(char.isalnum() for char in symbol):
        return "no tiene letras ni cifras"
    return None


def _flex_raw_payload(element) -> dict:
    """Atributos XML crudos (prueba fiscal), con los códigos del bróker aparte.

    Flex ``notes`` no son notas del usuario: son códigos de la leyenda oficial
    del extracto (O = Opening Trade, P = Partial Execution, C = Closing Trade,
    Ca = Cancelled...; ibkrguides.com/reportingreference/reportguide/codes_default.htm).
    Se conservan como ``ibkr_notes`` para no ocupar ``notes``, el campo de
    notas del usuario (el alta/edición manual escriben ahí y la API lo sirve
    como nota).
    """
    payload = dict(element.attrib)
    if "notes" in payload:
        payload["ibkr_notes"] = payload.pop("notes")
    return payload


def _shown_symbol(symbol: str) -> str:
    shown = "".join(char if char.isprintable() else "?" for char in symbol)
    return shown if len(shown) <= 30 else shown[:30] + "…"


def _flex_symbol_problem(element: ElementTree.Element) -> str | None:
    """Símbolo imposible en una fila que se importaría como acción, fondo o cobro."""
    if _tag_name(element) not in _SYMBOL_ROW_TAGS or _is_non_share_row(element):
        return None
    if (_attr(element, "assetCategory") or "").upper() == "CASH":
        return None  # cambio de divisa (EUR.USD): va al libro de divisas
    return _symbol_problem(_attr(element, "symbol", "underlyingSymbol"))


def _is_negative_number(value: str | None) -> bool:
    """Un precio de operación negativo no cabe en la cartera (la BD lo rechaza)."""
    if value in (None, ""):
        return False
    parsed = parse_localized_number(value)
    return parsed is not None and parsed[0] < 0


# Orden de las fechas «nn/nn/aaaa» del Flex que se está leyendo. IBKR deja
# elegir el formato de fecha de la Flex Query (MM/dd/yyyy por defecto, pero
# también dd/MM/yyyy, el natural en España). Se decide por fichero en
# validate_flex_xml/import_flex_xml; fuera de ellos vale mm/dd (lo de siempre).
_FLEX_SLASH_DAY_FIRST: ContextVar[bool] = ContextVar("ibkr_flex_slash_day_first", default=False)
_SLASH_VALUE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})(?:[;, ].*)?$")


def _date_formats() -> tuple[str, ...]:
    slash = (
        ("%d/%m/%Y", "%d/%m/%y") if _FLEX_SLASH_DAY_FIRST.get() else ("%m/%d/%Y", "%m/%d/%y")
    )
    return ("%Y-%m-%d", "%Y%m%d", *slash, "%d-%b-%y", "%d-%b-%Y")


def _flex_slash_day_first(root: ElementTree.Element) -> bool | None:
    """Orden día/mes de las fechas con barra de UN Flex (todas las filas).

    Un primer número > 12 solo puede ser día (dd/MM); un segundo > 12, solo
    mm/dd. Sin evidencia se mantiene mm/dd (formato por defecto de IBKR).
    Evidencia en los dos sentidos -> ``None`` (fichero incoherente).
    """
    day_first_seen = month_first_seen = False
    for element in root.iter():
        for value in element.attrib.values():
            match = _SLASH_VALUE.match(value.strip())
            if not match:
                continue
            first, second = int(match.group(1)), int(match.group(2))
            day_first_seen |= first > 12 and 1 <= second <= 12
            month_first_seen |= second > 12 and 1 <= first <= 12
    if day_first_seen and month_first_seen:
        return None
    return day_first_seen


_MIXED_FLEX_DATES = (
    "Las fechas del Flex mezclan dd/MM/aaaa y MM/dd/aaaa: no se puede saber qué fecha es "
    "cada fila. Configura la Flex Query con fechas aaaaMMdd (o aaaa-MM-dd) y descárgala de nuevo."
)


def _is_date(value: str | None) -> bool:
    if not value:
        return False
    normalized = value.split(";", 1)[0].split(" ", 1)[0].rstrip(",")
    for fmt in _date_formats():
        try:
            datetime.strptime(normalized, fmt)
            return True
        except ValueError:
            continue
    return False


def _trim_xml_lead(xml_text: str) -> str:
    """Quita BOM y líneas en blanco delante de «<?xml …?>» (copiar desde el navegador).

    El parser exige la declaración en el primer carácter: antes salía «XML or text
    declaration not at start of entity» y se rechazaba un Flex correcto.
    """
    if isinstance(xml_text, str):
        return xml_text.lstrip("\ufeff \t\r\n")
    return xml_text


def validate_flex_xml(xml_text: str) -> list[str]:
    """Valida un Flex Query XML de IBKR (fechas con barra: orden por fichero)."""
    xml_text = _trim_xml_lead(xml_text)
    try:
        root = DefusedElementTree.fromstring(xml_text) if xml_text and xml_text.strip() else None
    except EntitiesForbidden:
        return [_XML_ENTITIES_MSG]
    except ElementTree.ParseError:
        root = None
    day_first = _flex_slash_day_first(root) if root is not None else False
    if day_first is None:
        return [_MIXED_FLEX_DATES]
    token = _FLEX_SLASH_DAY_FIRST.set(day_first)
    try:
        return _validate_flex_xml(xml_text)
    finally:
        _FLEX_SLASH_DAY_FIRST.reset(token)


def _validate_flex_xml(xml_text: str) -> list[str]:
    """Valida un Flex Query XML de IBKR.

    Devuelve una lista de errores accionables en español
    (``fila N (TAG …): qué falla y cómo arreglarlo``).
    Lista vacía = fichero válido. No toca la base de datos.
    """
    errors: list[str] = []
    if not xml_text or not xml_text.strip():
        return ["El fichero está vacío: descarga de nuevo el Flex Query XML desde IBKR (Informes > Flex Queries)."]
    try:
        root = DefusedElementTree.fromstring(xml_text)
    except EntitiesForbidden:
        return [_XML_ENTITIES_MSG]
    except ElementTree.ParseError as exc:
        return [
            f"El XML no se puede leer ({exc}): el fichero está incompleto o no es XML. "
            "Descarga de nuevo el Flex Query completo desde IBKR sin abrirlo ni editarlo."
        ]
    if _tag_name(root) != "FlexQueryResponse":
        # Aceptamos cualquier raíz que contenga statements; si no hay
        # ninguna etiqueta conocida, no es un Flex Query.
        tags = {_tag_name(el) for el in root.iter()}
        if not tags & {"OpenPosition", "Trade", "CashTransaction", "CashReport", "CorporateAction", "FlexStatement"}:
            return [
                f"La raíz <{_tag_name(root)}> no parece un Flex Query de IBKR: no contiene "
                "OpenPosition, Trade, CashTransaction ni CashReport. Revisa que el fichero "
                "sea el XML del Flex Query (no el CSV ni un extracto parcial)."
            ]
    # IBKR can return a successful XML with real quantities but placeholder
    # zero costs. Reject the whole snapshot before any write or reconciliation.
    for element in root.iter():
        if _tag_name(element) == "Message":
            message = " ".join(" ".join(element.itertext()).lower().split())
            if "realized p/l is not ready" in message and "disabled" in message:
                return [_PNL_NOT_READY_MESSAGE]
    for index, element in enumerate(root.iter(), start=1):
        tag = _tag_name(element)
        symbol_problem = _flex_symbol_problem(element)
        if symbol_problem:
            raw_symbol = _attr(element, "symbol", "underlyingSymbol") or ""
            errors.append(
                f"Fila {index} ({tag}): el símbolo '{_shown_symbol(raw_symbol)}' {symbol_problem}. "
                "Esa fila se omite; revísala a mano."
            )
            continue
        if tag == "OpenPosition":
            symbol = _attr(element, "symbol", "underlyingSymbol")
            if not symbol:
                errors.append(
                    f"Fila {index} (OpenPosition): falta el símbolo (atributo symbol). "
                    "Esa posición se omite; revisa la query en IBKR para que incluya la columna Symbol."
                )
            missing_fields = _missing_position_fields(element)
            if symbol and missing_fields:
                errors.append(
                    f"Fila {index} (OpenPosition {symbol}): faltan {', '.join(missing_fields)}. "
                    "Esa posición se omite para no crear ceros ni una fecha inventada; "
                    "incluye esas columnas en la Flex Query."
                )
            for attr in ("position", "quantity"):
                raw = _attr(element, attr)
                if raw is not None and not _is_number(raw):
                    errors.append(
                        f"Fila {index} (OpenPosition {symbol or '?'}): la cantidad '{raw}' "
                        f"(atributo {attr}) {_nan_reason(raw)}. Corrige el valor o excluye la fila."
                    )
                    break
            for attr in ("markPrice", "marketPrice", "price", "positionValue", "marketValue",
                         "costBasisPrice", "costPrice", "avgPrice"):
                raw = _attr(element, attr)
                if raw is not None and not _is_number(raw):
                    errors.append(
                        f"Fila {index} (OpenPosition {symbol or '?'}): el precio/valor '{raw}' "
                        f"(atributo {attr}) {_nan_reason(raw)}. Corrige el valor o excluye la fila."
                    )
                    break
            if symbol and not missing_fields:
                errors.extend(_flex_position_amount_errors(f"Fila {index} (OpenPosition {symbol})", element))
                errors.extend(_flex_position_pnl_errors(f"Fila {index} (OpenPosition {symbol})", element))
        elif tag == "Trade":
            symbol = _attr(element, "symbol", "underlyingSymbol")
            if not symbol:
                errors.append(
                    f"Fila {index} (Trade): falta el símbolo (atributo symbol). "
                    "Esa operación se omite; revisa que la query incluya la columna Symbol."
                )
            missing_trade_fields = _missing_trade_fields(element)
            if symbol and missing_trade_fields:
                errors.append(
                    f"Fila {index} (Trade {symbol}): faltan {', '.join(missing_trade_fields)}. "
                    "Esa operación se omite para no inventar 0 ni USD; incluye esas "
                    "columnas en la Flex Query."
                )
            raw_qty = _attr(element, "quantity", "shares")
            if raw_qty is not None and not _is_number(raw_qty):
                errors.append(
                    f"Fila {index} (Trade {symbol or '?'}): la cantidad '{raw_qty}' {_nan_reason(raw_qty)}. "
                    "Corrige el valor o excluye la fila."
                )
            raw_price = _attr(element, "tradePrice", "price")
            if raw_price is not None and not _is_number(raw_price):
                errors.append(
                    f"Fila {index} (Trade {symbol or '?'}): el precio '{raw_price}' {_nan_reason(raw_price)}. "
                    "Corrige el valor o excluye la fila."
                )
            elif _is_negative_number(raw_price):
                errors.append(
                    f"Fila {index} (Trade {symbol or '?'}): el precio '{raw_price}' es negativo. "
                    "Esa operación se omite; revísala a mano."
                )
            elif (
                _is_number(raw_price)
                and _decimal(raw_price) == 0
                and (_attr(element, "assetCategory") or "").upper() != "CASH"
                and not _is_non_share_row(element)
            ):
                # Un precio 0 explícito puede ser una entrega gratuita legítima:
                # se importa, pero no en silencio.
                errors.append(
                    f"Fila {index} (Trade {symbol or '?'}): precio 0 explícito; no se "
                    "omite, pero queda marcada para revisión."
                )
            errors.extend(_flex_trade_amount_errors(f"Fila {index} (Trade {symbol or '?'})", element))
            raw_date = _attr(element, "tradeDate", "dateTime", "date")
            if raw_date is not None and not _is_date(raw_date):
                errors.append(
                    f"Fila {index} (Trade {symbol or '?'}): la fecha '{raw_date}' no tiene un formato "
                    "reconocido (usa AAAA-MM-DD). Corrige el valor o excluye la fila."
                )
        elif tag == "CashTransaction":
            raw_amount = _attr(element, "amount", "netCash", "proceeds")
            missing_cash_fields = _missing_cash_fields(element)
            if missing_cash_fields:
                errors.append(
                    f"Fila {index} (CashTransaction): faltan {', '.join(missing_cash_fields)}. "
                    "Esa fila se omite para no inventar 0 ni USD; incluye esas columnas "
                    "en la Flex Query."
                )
            if raw_amount is not None and not _is_number(raw_amount):
                errors.append(
                    f"Fila {index} (CashTransaction): el importe '{raw_amount}' {_nan_reason(raw_amount)}. "
                    "Corrige el valor o excluye la fila."
                )
            errors.extend(
                _flex_amount_errors(f"Fila {index} (CashTransaction)", (("el importe", raw_amount, _MAX_NUMERIC_20_6),))
            )
            raw_date = _attr(element, "dateTime", "date", "tradeDate")
            if raw_date is not None and not _is_date(raw_date):
                errors.append(
                    f"Fila {index} (CashTransaction): la fecha '{raw_date}' no tiene un formato "
                    "reconocido (usa AAAA-MM-DD). Corrige el valor o excluye la fila."
                )
        elif tag in ("CashReport", "CashReportCurrency"):
            if _is_cash_summary_row(element):
                continue
            if not _attr(element, "currency"):
                errors.append(
                    f"Fila {index} (CashReport): falta la divisa (atributo currency). "
                    "Ese saldo se omite; revisa que la query incluya la columna Currency."
                )
            raw_cash = _attr(element, "endingCash", "cash", "balance")
            if raw_cash is not None and not _is_number(raw_cash):
                errors.append(
                    f"Fila {index} (CashReport): el saldo '{raw_cash}' {_nan_reason(raw_cash)}. "
                    "Corrige el valor o excluye la fila."
                )
            errors.extend(_flex_amount_errors(f"Fila {index} (CashReport)", (("el saldo", raw_cash, _MAX_NUMERIC_20_2),)))
            cash_currency = _attr(element, "currency") or "?"
            errors.extend(_flex_cash_extra_errors(f"Fila {index} (CashReport {cash_currency})", element))
    return errors


# Columnas aceptadas (minúsculas) para el CSV de actividad de IBKR.
_CSV_REQUIRED_COLUMNS = ("symbol", "action", "quantity", "price", "date")
_CSV_COLUMN_ALIASES = {
    "external_id": ("tradeid", "transactionid", "ibexecid", "external_id"),
    "symbol": {"symbol", "ticker", "underlyingsymbol"},
    "action": {"action", "buysell", "transactiontype", "type", "side"},
    "quantity": {"quantity", "shares", "position"},
    "price": {"price", "tradeprice", "avgprice"},
    "date": {"date", "tradedate", "datetime"},
    "fees": {"fees", "commission", "ibcommission"},
    "currency": {"currency", "currencyprimary"},
    "isin": {"isin"},
    # Flex Query exportada como CSV: tipo de activo y multiplicador del contrato.
    "asset_category": {"assetclass", "assetcategory"},
    "multiplier": {"multiplier"},
    "level_of_detail": {"levelofdetail"},
}

# En el CSV tambien se omiten los cambios de divisa (CASH, simbolo EUR.USD):
# no son acciones y este importador no asienta conversiones.
_CSV_NON_SHARE_ASSET_CATEGORIES = frozenset({"OPT", "FOP", "FUT", "BOND", "WAR", "IOPT", "CASH"})


def _normalize_csv_header(cell: str) -> str:
    """Nombre de columna comparable con los alias.

    Sin BOM (Excel «CSV UTF-8»), en minusculas y solo letras, digitos y ``_``:
    la Flex Query de IBKR exporta «Buy/Sell» y debe casar con ``buysell``.
    """
    return re.sub(r"[^a-z0-9_]", "", cell.replace("\ufeff", "").strip().lower())


def _map_csv_columns(header: list[str]) -> dict[str, int] | None:
    normalized = [_normalize_csv_header(cell) for cell in header]
    mapping: dict[str, int] = {}
    for canonical, aliases in _CSV_COLUMN_ALIASES.items():
        for position, cell in enumerate(normalized):
            if cell in aliases:
                mapping.setdefault(canonical, position)
                break
    if any(column not in mapping for column in _CSV_REQUIRED_COLUMNS):
        return None
    return mapping


def _csv_trade_action(value: str | None) -> str | None:
    normalized = (value or "").strip().lower()
    if normalized in {"buy", "bot", "b"}:
        return "buy"
    if normalized in {"sell", "sold", "s"}:
        return "sell"
    return None


def _csv_delimiter(csv_text: str) -> str:
    """Separador del CSV, decidido por la CABECERA (no por las celdas).

    Excel/LibreOffice en español exportan «CSV» con «;» porque la coma es el
    decimal (12,50). Solo cuenta la primera línea con contenido, así una
    celda entrecomillada con «;» en un CSV de comas no cambia la lectura.
    """
    header = next((line for line in csv_text.splitlines() if line.strip()), "")
    return ";" if header.count(";") > header.count(",") else ","


def _csv_rows(csv_text: str) -> list[list[str]]:
    text = csv_text.strip()
    # newline="": filas acabadas en \r a secas («CSV (Macintosh)») y
    # csv.Error como error de importación (400), no como 500.
    try:
        return list(csv.reader(io.StringIO(text, newline=""), delimiter=_csv_delimiter(text)))
    except csv.Error as exc:
        raise IBKRImportError(
            "El CSV está mal formado y no se puede leer; expórtalo de nuevo desde IBKR"
        ) from exc


def _numbered_csv_rows(csv_text: str) -> list[tuple[int, list[str]]]:
    """Filas con contenido y su número de fila en la hoja (1 = primera línea).

    Las filas vacías (línea en blanco o «,,,,» de una fila vaciada en Excel)
    se descartan DESPUÉS de numerar: así «Fila N» de un error es la fila N
    que el usuario ve al abrir el fichero. ``_csv_rows`` lee el texto sin los
    saltos de línea iniciales; se suman aquí. Una celda entrecomillada con
    salto de línea sigue siendo una sola fila, como en la hoja.
    """
    leading = csv_text[: len(csv_text) - len(csv_text.lstrip())]
    offset = len(re.findall(r"\r\n|\r|\n", leading))
    return [
        (number, row)
        for number, row in enumerate(_csv_rows(csv_text), start=1 + offset)
        if any(cell.strip() for cell in row)
    ]


_SLASH_DATE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})$")


def _date_token(value: str | None) -> str:
    return (value or "").strip().split(";", 1)[0].split(" ", 1)[0]


def _csv_slash_day_first(day_cells: list[str], delimiter: str) -> bool | None:
    """Orden de las fechas «nn/nn/aaaa» de UN fichero CSV.

    Excel/LibreOffice en español guardan las fechas como dd/mm/aaaa (y usan
    «;» porque la coma es el decimal); IBKR en inglés escribe mm/dd/aaaa. Se
    decide por fichero: un primer número > 12 solo puede ser día, un segundo
    número > 12 solo puede ser día en mm/dd. Sin evidencia, manda el
    separador («;» = es-ES = día primero). Evidencia en los dos sentidos ->
    ``None``: el fichero mezcla formatos y cualquier lectura falsearía fechas.
    """
    day_first_seen = month_first_seen = False
    for cell in day_cells:
        match = _SLASH_DATE.match(_date_token(cell))
        if not match:
            continue
        first, second = int(match.group(1)), int(match.group(2))
        # Solo cuenta una fecha válida en UN orden («32/13/2026» no es
        # evidencia de nada: será un error de esa fila).
        day_first_seen |= first > 12 and 1 <= second <= 12
        month_first_seen |= second > 12 and 1 <= first <= 12
    if day_first_seen and month_first_seen:
        return None
    if day_first_seen or month_first_seen:
        return day_first_seen
    return delimiter == ";"


def _csv_date_value(value: str | None, day_first: bool) -> date | None:
    """Fecha de una celda CSV con el orden del fichero; None si no es fecha."""
    token = _date_token(value)
    if not token:
        return None
    slash = _SLASH_DATE.match(token)
    if slash:
        year = "%Y" if len(slash.group(3)) == 4 else "%y"
        fmt = f"%d/%m/{year}" if day_first else f"%m/%d/{year}"
        try:
            return datetime.strptime(token, fmt).date()
        except ValueError:
            return None
    return _date(token) if _is_date(token) else None


def validate_ibkr_csv(csv_text: str) -> list[str]:
    """Valida un CSV de actividad de IBKR (cabecera + filas).

    Devuelve errores accionables en español con número de fila.
    Lista vacía = fichero válido. No toca la base de datos.
    """
    if not csv_text or not csv_text.strip():
        return ["El fichero está vacío: exporta de nuevo la actividad desde IBKR en formato CSV."]
    try:
        numbered = _numbered_csv_rows(csv_text)
    except csv.Error as exc:
        return [
            f"El CSV no se puede leer ({exc}): revisa que el fichero use comas como separador "
            "y que no esté corrupto."
        ]
    rows = [row for _, row in numbered]
    if len(rows) < 2:
        return [
            "El CSV no contiene filas de datos: debe tener una fila de cabecera "
            "(symbol, action, quantity, price, date) y al menos una operación."
        ]
    mapping = _map_csv_columns(rows[0])
    if mapping is None:
        return [
            "La cabecera del CSV no tiene las columnas obligatorias: symbol, action, quantity, price y date "
            "(se aceptan alias como ticker, buySell, shares, tradePrice o tradeDate). "
            f"Cabecera encontrada: {', '.join(rows[0])}."
        ]
    date_cells = [
        row[mapping["date"]] for row in rows[1:] if mapping["date"] < len(row)
    ]
    day_first = _csv_slash_day_first(date_cells, _csv_delimiter(csv_text.strip()))
    if day_first is None:
        return [
            "Las fechas del CSV mezclan dd/mm/aaaa y mm/dd/aaaa (hay filas con día > 12 en "
            "las dos posiciones): no se puede saber qué fecha es cada operación. Exporta de "
            "nuevo con fechas AAAA-MM-DD."
        ]
    errors: list[str] = []
    for line_number, row in numbered[1:]:
        symbol = row[mapping["symbol"]].strip() if mapping["symbol"] < len(row) else ""
        if not symbol:
            errors.append(
                f"Fila {line_number} del CSV: falta el símbolo. Indica el ticker (p. ej. AAPL) o elimina la fila."
            )
            continue
        category_at = mapping.get("asset_category")
        category = row[category_at].strip().upper() if category_at is not None and category_at < len(row) else ""
        symbol_problem = None if category in _CSV_NON_SHARE_ASSET_CATEGORIES else _symbol_problem(symbol)
        if symbol_problem:
            errors.append(
                f"Fila {line_number} del CSV: el símbolo '{_shown_symbol(symbol)}' {symbol_problem}. "
                "Corrige el ticker o elimina la fila."
            )
            continue
        raw_action = row[mapping["action"]].strip() if mapping["action"] < len(row) else ""
        action = _csv_trade_action(raw_action)
        if not raw_action:
            errors.append(
                f"Fila {line_number} del CSV ({symbol}): falta la acción. Usa 'buy' o 'sell' "
                "o elimina la fila."
            )
        elif action is None:
            errors.append(
                f"Fila {line_number} del CSV ({symbol}): la acción '{raw_action}' no es buy ni sell. "
                "Corrige el valor o elimina la fila."
            )
        quantity = row[mapping["quantity"]].strip() if mapping["quantity"] < len(row) else ""
        if not _is_number(quantity):
            errors.append(
                f"Fila {line_number} del CSV ({symbol}): la cantidad '{quantity}' {_nan_reason(quantity)}. "
                "Corrige el valor o elimina la fila."
            )
        price = row[mapping["price"]].strip() if mapping["price"] < len(row) else ""
        if not _is_number(price):
            errors.append(
                f"Fila {line_number} del CSV ({symbol}): el precio '{price}' {_nan_reason(price)}. "
                "Corrige el valor o elimina la fila."
            )
        # Topes de Transaction (los de POST /transactions, #2606): un importe
        # que no cabe hacía fallar el INSERT en Postgres y se perdía el fichero.
        for word, value, ceiling in (
            ("la cantidad", quantity, _MAX_NUMERIC_20_6),
            ("el precio", price, _MAX_NUMERIC_20_6),
        ):
            if _is_number(value) and _exceeds(value, ceiling):
                errors.append(
                    f"Fila {line_number} del CSV ({symbol}): {word} '{value}' es demasiado grande. "
                    "Corrige el valor o elimina la fila."
                )
        fees_index = mapping.get("fees")
        fees = row[fees_index].strip() if fees_index is not None and fees_index < len(row) else ""
        if fees and (not _is_number(fees) or _exceeds(fees, _MAX_NUMERIC_20_2)):
            errors.append(
                f"Fila {line_number} del CSV ({symbol}): la comisión '{fees}' no es un importe válido. "
                "Corrige el valor o elimina la fila."
            )
        day = row[mapping["date"]].strip() if mapping["date"] < len(row) else ""
        if _csv_date_value(day, day_first) is None:
            errors.append(
                f"Fila {line_number} del CSV ({symbol}): la fecha '{day}' no tiene un formato "
                "reconocido (usa AAAA-MM-DD). Corrige el valor o elimina la fila."
            )
    return errors


def _is_cash_summary_row(element: ElementTree.Element) -> bool:
    """Filas de efectivo que no son un saldo por divisa.

    El total en divisa base (BASE_SUMMARY) no es una divisa, y el contenedor
    <CashReport> del Flex real no lleva atributos: solo agrupa CashReportCurrency.
    """
    if not element.attrib and len(element) > 0:
        return True
    currency = (_attr(element, "currency") or "").upper()
    level = (_attr(element, "levelOfDetail") or "").lower()
    return currency == "BASE_SUMMARY" or level == "basecurrency"


def _tag_name(element: ElementTree.Element) -> str:
    return element.tag.rsplit("}", 1)[-1]


_MACHINE_DECIMAL = re.compile(r"^[+-]?\d+(?:\.\d+)?$")


def _decimal(value: str | None, default: str = "0") -> Decimal:
    if value in (None, ""):
        return Decimal(default)
    # Los atributos del Flex XML son numeros de maquina: el punto es SIEMPRE el
    # decimal. parse_localized_number lee "32.725" como 32725 (agrupacion es-ES):
    # vendia ZETA a 32.725 US$ en vez de 32,725.
    plain = str(value).strip()
    if _MACHINE_DECIMAL.match(plain):
        return Decimal(plain)
    parsed = parse_localized_number(value)
    if parsed is None:
        # An unparseable amount must not become a silent 0: a zero cash flow is
        # a real fact, and coercing a corrupt one to zero writes a false entry
        # into the ledger and the tax report.
        raise IBKRImportError(
            f"Importe no interpretable: {value!r}. Usa notacion en-US (1,234.56) "
            "o es-ES (1.234,56)."
        )
    return parsed[0]


def _csv_decimal(value: str, *, decimal_comma: bool = False) -> Decimal:
    """Number from an IBKR CSV cell (en-US or es-ES notation).

    The old code stripped every comma, so "12,50" became 1250 and "1.234,56"
    became 1.23456. A cell without a comma that is a plain machine decimal
    ("100.25", "32.725") keeps the previous reading, so already imported rows
    keep their identity. A cell with a comma goes through the shared
    localized parser (same one the validation uses); "1,234" still reads as
    1234 and "1,5"/"12,50" as decimals. Not interpretable -> error, never 0.

    ``decimal_comma`` (a «;»-separated file, Excel es-ES): the comma is ALWAYS
    the decimal separator there, so "32,725" is 32.725 and not 32725 (a
    3-decimal IBKR price re-saved by Spanish Excel came out x1000).
    """
    plain = str(value).strip()
    if "," not in plain and _MACHINE_DECIMAL.match(plain):
        return Decimal(plain)
    if decimal_comma and plain.count(",") == 1 and "." not in plain:
        candidate = plain.replace(",", ".")
        if _MACHINE_DECIMAL.match(candidate):
            return Decimal(candidate)
    parsed = parse_localized_number(plain)
    if parsed is None:
        raise IBKRImportError(
            f"Importe no interpretable: {value!r}. Usa notacion en-US (1,234.56) "
            "o es-ES (1.234,56)."
        )
    return parsed[0]


def _legacy_csv_values(symbol: str, action: str, cell) -> list[str] | None:
    """Fingerprint values exactly as the pre-_csv_decimal importer built them."""
    try:
        return [
            symbol,
            action,
            str(abs(Decimal(cell("quantity").replace(",", "")).normalize())),
            str(Decimal(cell("price").replace(",", "")).normalize()),
            _date(cell("date")).isoformat(),
            str(abs(Decimal(cell("fees").replace(",", "")).normalize())) if cell("fees") else "0",
            cell("currency").upper() or "USD",
        ]
    except Exception:  # noqa: BLE001 - unreadable legacy form: no legacy identity
        return None


def _semicolon_v1_csv_values(symbol: str, action: str, cell) -> list[str] | None:
    """Fingerprint values as the first «;» importer (#2685) built them.

    It read a «;» file with the en-US rules: "32,725" -> 32725 and
    "05/03/2026" -> 3 May. Rows stored under THAT identity must be recognised
    on re-import, or the corrected reading inserts a twin.
    """
    try:
        return [
            symbol,
            action,
            str(abs(_csv_decimal(cell("quantity")).normalize())),
            str(_csv_decimal(cell("price")).normalize()),
            _date(cell("date")).isoformat(),
            str(abs(_csv_decimal(cell("fees")).normalize())) if cell("fees") else "0",
            cell("currency").upper() or "USD",
        ]
    except Exception:  # noqa: BLE001 - unreadable legacy form: no legacy identity
        return None


def _missing_position_fields(element: ElementTree.Element) -> list[str]:
    """Economic fields an OpenPosition needs so nothing is invented (F377).

    A missing quantity, price/value or report date must not become 0 / today:
    that would overwrite a real position with zeros and a made-up date.
    """
    missing: list[str] = []
    if _attr(element, "position", "quantity") is None:
        missing.append("cantidad (position)")
    if _attr(element, "markPrice", "marketPrice", "price", "positionValue", "marketValue") is None:
        missing.append("precio o valor de mercado (markPrice/positionValue)")
    raw_date = _attr(element, "reportDate", "asOfDate")
    if raw_date is None or not _is_date(raw_date):
        missing.append("fecha del informe (reportDate)")
    return missing


def _missing_trade_fields(element: ElementTree.Element) -> list[str]:
    """Campos económicos que un Trade de acciones necesita para no inventar 0/USD.

    Un precio, una cantidad o una divisa ausentes se guardaban como 0 / USD: la
    operación entraba en el FIFO fiscal con un coste falso. Los cambios de divisa
    (assetCategory=CASH) y los productos no accionarios se omiten por su propio
    camino y no exigen estos campos.
    """
    if (_attr(element, "assetCategory") or "").upper() == "CASH" or _is_non_share_row(element):
        return []
    missing: list[str] = []
    if _attr(element, "quantity", "shares") is None:
        missing.append("cantidad (quantity)")
    if _attr(element, "tradePrice", "price") is None:
        missing.append("precio (tradePrice)")
    if _attr(element, "currency") is None:
        missing.append("divisa (currency)")
    return missing


def _missing_cash_fields(element: ElementTree.Element) -> list[str]:
    """Campos que una CashTransaction necesita para no inventar 0/USD."""
    missing: list[str] = []
    if _attr(element, "amount", "netCash", "proceeds") is None:
        missing.append("importe (amount)")
    if _attr(element, "currency") is None:
        missing.append("divisa (currency)")
    return missing


def _missing_date_notice(
    tag: str, symbol: str | None, element: ElementTree.Element, raw_date: str | None = None
) -> str:
    """Aviso de fila omitida por fecha ausente o ilegible (nunca se usa «hoy»)."""
    ref = _attr(element, "tradeID", "transactionID", "trxID", "id")
    what = f"{tag} {symbol or '?'}" + (f" {ref}" if ref else "")
    if raw_date is None:
        return (
            f"{what}: falta la fecha (tradeDate/dateTime). Esa fila se omite para no "
            "inventar una fecha; incluye la columna de fecha en la Flex Query."
        )
    return (
        f"{what}: la fecha '{raw_date}' no tiene un formato reconocido (usa AAAA-MM-DD). "
        "Esa fila se omite; corrige el valor o excluye la fila."
    )


def _date(value: str | None) -> date:
    if not value:
        return date.today()
    normalized = value.split(";", 1)[0].split(" ", 1)[0].rstrip(",")
    for fmt in _date_formats():
        try:
            return datetime.strptime(normalized, fmt).date()
        except ValueError:
            continue
    return date.today()



# Categorías de IBKR cuyo coste NO es cantidad x precio (multiplicador del
# contrato o precio en % del nominal): opciones, opciones sobre futuros,
# futuros, bonos, warrants y productos estructurados.
_NON_SHARE_ASSET_CATEGORIES = frozenset({"OPT", "FOP", "FUT", "BOND", "WAR", "IOPT"})


def _is_non_share_row(element: ElementTree.Element) -> bool:
    """Fila de Flex que no es una acción ni un fondo (no cabe en el libro)."""
    if (_attr(element, "assetCategory") or "").upper() in _NON_SHARE_ASSET_CATEGORIES:
        return True
    multiplier = _attr(element, "multiplier")
    parsed = parse_localized_number(multiplier) if multiplier is not None else None
    return parsed is not None and parsed[0] != 1

def parse_fx_trade(element: ElementTree.Element) -> dict | None:
    """Cambio de divisa de un Trade con assetCategory CASH (simbolo ``EUR.USD``).

    Fuente: ibflex ``Trade`` (assetCategory=CASH, buySell, quantity, tradePrice,
    proceeds) e IBKR Flex Trades: «Proceeds ... negative for buys and positive
    for sales». Par ``BASE.QUOTE``: BUY compra BASE y gasta QUOTE; SELL vende
    BASE y recibe QUOTE. Sin lado, fecha o importes legibles: None (se omite,
    nunca se inventa). Las comisiones no se restan del importe cambiado.
    """
    symbol = (_attr(element, "symbol") or "").upper().strip()
    if "." not in symbol:
        return None
    base, _, quote = symbol.partition(".")
    side = (_attr(element, "buySell") or "").upper().strip()
    raw_date = _attr(element, "tradeDate", "dateTime", "date")
    if not base or not quote or side not in {"BUY", "SELL"} or not _is_date(raw_date):
        return None
    raw_qty = _attr(element, "quantity")
    raw_proceeds = _attr(element, "proceeds")
    raw_price = _attr(element, "tradePrice", "price")
    if not _is_number(raw_qty):
        return None
    base_amount = abs(_decimal(raw_qty))
    if _is_number(raw_proceeds):
        quote_amount = abs(_decimal(raw_proceeds))
    elif _is_number(raw_price):
        quote_amount = base_amount * abs(_decimal(raw_price))
    else:
        return None
    if base_amount <= 0 or quote_amount <= 0:
        return None
    if side == "BUY":
        disposed, acquired = (quote, quote_amount), (base, base_amount)
    else:
        disposed, acquired = (base, base_amount), (quote, quote_amount)
    return {
        "trade_date": _date(raw_date),
        "disposed_currency": disposed[0],
        "disposed_amount": disposed[1],
        "acquired_currency": acquired[0],
        "acquired_amount": acquired[1],
        "external_id": _attr(element, "tradeID", "transactionID", "ibExecID"),
    }


def _prune_raw_rows_safely(db: Session) -> int:
    """Retención de filas crudas (A7) en un savepoint: si falla, la importación sigue."""
    from app.core.config import get_settings
    from app.services.ibkr_raw_retention import prune_ibkr_raw_rows

    try:
        with db.begin_nested():
            return prune_ibkr_raw_rows(db, keep_days=get_settings().ibkr_raw_rows_retention_days)
    except Exception:  # noqa: BLE001 - la poda nunca rompe una importación válida
        return 0


def collect_raw_rows(root: ElementTree.Element) -> list[dict]:
    """Todas las filas con atributos de cada FlexStatement, tal cual vienen.

    Una fila es cualquier elemento con atributos bajo una seccion del
    statement (tambien anidados, p. ej. Lot dentro de OpenPositions y secciones
    futuras que aun no conocemos). Los contenedores sin atributos no son filas.
    ``path`` es la ruta desde la seccion; el hash incluye ruta, cuenta y todos
    los atributos, asi un valor corregido es una fila nueva.
    """
    rows: list[dict] = []
    for statement in (e for e in root.iter() if _tag_name(e) == "FlexStatement"):
        statement_account = statement.attrib.get("accountId")

        def walk(node: ElementTree.Element, trail: list[str]) -> None:
            for child in node:
                path = [*trail, _tag_name(child)]
                if child.attrib:
                    payload = dict(child.attrib)
                    account = payload.get("accountId") or statement_account
                    digest = hashlib.sha256(
                        json.dumps([ "/".join(path), account, sorted(payload.items())], ensure_ascii=False).encode()
                    ).hexdigest()
                    rows.append(
                        {
                            "account_id": (account or None),
                            "section": path[0],
                            "path": "/".join(path),
                            "row_hash": digest,
                            "payload": payload,
                        }
                    )
                walk(child, path)

        walk(statement, [])
    return rows


# IBKR Flex corporate-action codes that change the share count: forward split,
# reverse split, stock dividend and spin-off.
_SHARE_COUNT_CORPORATE_ACTIONS = frozenset({"FS", "RS", "SD", "SO"})


def _flex_ticker(symbol: str, element: ElementTree.Element | None) -> str:
    """Company.ticker a Flex row maps to: the ISIN-verified listing, else the symbol."""
    from app.services.listing_identity import reviewed_listing

    listing = reviewed_listing(_attr(element, "isin") if element is not None else None)
    return listing.ticker if listing else symbol.upper().strip()


_FLEX_SPLIT_RATIO = re.compile(r"SPLIT\s+(\d+(?:\.\d+)?)\s+FOR\s+(\d+(?:\.\d+)?)", re.IGNORECASE)


def _flex_split(element: ElementTree.Element, ca_type: str, symbol: str) -> dict | None:
    """Split (FS) o contrasplit (RS) del Flex con ratio y fecha legibles, o None.

    IBKR describe el evento como «SPLIT 10 FOR 1» (10 acciones nuevas por 1) o
    «SPLIT 1 FOR 10» (contrasplit). El ratio guardado es acciones después /
    antes, igual que ``SplitIngestionService``. SD/SO (dividendo en acciones,
    escisión) no son un ratio sobre la misma empresa: siguen solo como aviso.
    """
    if ca_type not in {"FS", "RS"} or symbol == "?":
        return None
    match = _FLEX_SPLIT_RATIO.search(_attr(element, "description", "actionDescription") or "")
    raw_date = re.sub(r"[^0-9]", "", (_attr(element, "dateTime", "reportDate", "date") or "").split(";", 1)[0])[:8]
    if not match or len(raw_date) != 8:
        return None
    try:
        effective = datetime.strptime(raw_date, "%Y%m%d").date()
        numerator, denominator = Decimal(match.group(1)), Decimal(match.group(2))
    except (ValueError, InvalidOperation):
        return None
    if numerator <= 0 or denominator <= 0:
        return None
    ratio = (numerator / denominator).quantize(Decimal("1e-10"))
    # El tipo de IBKR y el ratio deben decir lo mismo; si no, solo aviso.
    if (ca_type == "FS" and ratio <= 1) or (ca_type == "RS" and ratio >= 1):
        return None
    return {
        "ticker": _flex_ticker(symbol, element),
        "symbol": symbol,
        "ca_type": ca_type,
        "effective_date": effective,
        "ratio": ratio,
        "label": f"{match.group(1)} por {match.group(2)}",
    }


def _record_flex_splits(db: Session, splits: list[dict], row_errors: list[str]) -> None:
    """A6: registra cada split del Flex como acción corporativa PENDIENTE.

    No se aplica en la importación: aplicarlo reescribe cantidades y coste del
    libro y, sin cierre post-split verificado, deja la posición en suspensión de
    valoración. Ese paso es ``CorporateActionService.apply_action`` (un clic en
    Acciones corporativas), que conserva el coste total. Mismo criterio de
    duplicado que la ingesta de proveedores (±3 días, mismo ratio): un split ya
    traído de Yahoo/FMP o de una importación anterior no se registra dos veces.
    """
    from app.models import CorporateAction
    from app.services.company_resolver import resolve_company
    from app.services.split_ingestion_service import SplitIngestionService

    for split in splits:
        company = resolve_company(db, split["ticker"])
        where = f"{split['ca_type']} de {split['symbol']} ({split['effective_date'].isoformat()}, {split['label']})"
        if company is None:
            notice = (
                f"Acción corporativa {where} no se aplica al libro de operaciones: "
                "regístrala en Acciones corporativas para que el coste y el FIFO fiscal cuadren."
            )
        else:
            existing = SplitIngestionService._existing_record(db, company, split)
            if existing is None:
                db.add(CorporateAction(
                    company_id=company.id,
                    action_type="split" if split["ratio"] > 1 else "reverse_split",
                    effective_date=split["effective_date"],
                    ratio=split["ratio"],
                    description=f"IBKR Flex: split {split['label']}",
                    applied=False,
                    source="ibkr_flex",
                ))
                db.flush()
                # La lista de dedup de la compania se cachea por sesion (#5975): sin
                # invalidarla, reimportar el mismo Flex en la misma sesion no veia
                # este split y lo duplicaba. Se descarta (no se amplia) para que un
                # rollback posterior no deje la cache con una fila que ya no existe.
                db.info.get(SplitIngestionService._dedup_cache_key, {}).pop(company.id, None)
                state = "registrada como pendiente"
            else:
                state = "ya aplicada" if existing.applied else "ya estaba pendiente"
            notice = (
                f"Acción corporativa {where} {state} en Acciones corporativas"
                + ("." if existing is not None and existing.applied else
                   ": aplícala allí para que el coste y el FIFO fiscal cuadren.")
            )
        if notice not in row_errors:
            row_errors.append(notice)


def _attr(element: ElementTree.Element, *names: str) -> str | None:
    lowered = {key.lower(): value for key, value in element.attrib.items()}
    for name in names:
        value = lowered.get(name.lower())
        if value not in (None, ""):
            return value
    return None


def _matches_trade_day(raw: str, day: date, day_first: object) -> bool:
    token = _date_token(raw).rstrip(",")
    if (len(token) == 8 and token.isdigit()) or (len(token) == 10 and token[4] == token[7] == "-"):
        try:
            return date.fromisoformat(token) == day
        except ValueError:
            return False
    if "/" in token:
        # Una fila anterior al indicador solo prueba la fecha si no hay dos
        # interpretaciones: 15/03 es inequívoco; 05/03 no lo es.
        formats = []
        if day_first is not False:
            formats.extend(("%d/%m/%Y", "%d/%m/%y"))
        if day_first is not True:
            formats.extend(("%m/%d/%Y", "%m/%d/%y"))
        possible = set()
        for fmt in formats:
            try:
                possible.add(datetime.strptime(token, fmt).date())
            except ValueError:
                continue
        return possible == {day}
    # _date tiene un respaldo a hoy: no debe convertir texto roto en evidencia.
    return _is_date(token) and _date(token) == day


def matches_flex_buy(trade: Transaction, ticker: str) -> bool:
    """Contrasta la compra con la ejecución Flex original, no solo con su ID."""
    raw = trade.raw_payload or {}
    fields = {key.lower(): value for key, value in raw.items()}

    def field(*names: str) -> str:
        for name in names:
            value = fields.get(name.lower())
            if value not in (None, ""):
                return value if isinstance(value, str) else ""
        return ""

    from app.services.listing_identity import reviewed_listing

    if any(key in fields and not isinstance(fields[key], str) for key in ("ibcommission", "commission", "fees")):
        return False
    listing = reviewed_listing(field("isin"))
    symbol = field("symbol", "underlyingSymbol").strip().upper()
    if (
        trade.action != "buy"
        or not symbol
        or (listing.ticker if listing else symbol) != ticker
        or field("tradeID", "transactionID", "ibExecID") != trade.external_id
        or field("buySell", "transactionType", "tradeType").strip().lower() not in {"buy", "bot", "b"}
        or currency_key(field("currency")) != currency_key(trade.currency)
        or not _matches_trade_day(
            field("tradeDate", "dateTime", "date"), trade.trade_date, raw.get("_flex_day_first")
        )
    ):
        return False

    # Solo se tolera el redondeo de las columnas Numeric(20,6/4),
    # nunca el margen mucho mayor del total agregado de la posición.
    try:
        quantity = abs(_decimal(field("quantity", "shares")))
        price = _decimal(field("tradePrice", "price"))
        fees = abs(_decimal(field("ibCommission", "commission", "fees")))
        return (
            abs(quantity - trade.quantity) <= Decimal("0.0000005")
            and abs(price - trade.price) <= Decimal("0.0000005")
            and abs(fees - trade.fees) <= Decimal("0.00005")
        )
    except (IBKRImportError, InvalidOperation):
        return False


def _statement_identity_blockers(
    root: ElementTree.Element, *, expected_account_id: str, max_age_days: int
) -> list[str]:
    """Cuenta y fecha del extracto. Se evalua ANTES de escribir nada."""
    reasons: list[str] = []
    expected = expected_account_id.strip().upper()
    statements = [e for e in root.iter() if _tag_name(e) == "FlexStatement"]
    if len(statements) != 1:
        return [f"se esperaba 1 FlexStatement y hay {len(statements)}"]
    statement = statements[0]
    account = (statement.attrib.get("accountId") or "").strip().upper()
    if account != expected:
        reasons.append("la cuenta del extracto no es la esperada")
    raw_to = (statement.attrib.get("toDate") or "").split(";", 1)[0].strip()
    to_date: date | None = None
    for fmt in ("%Y%m%d", "%Y-%m-%d"):
        try:
            to_date = datetime.strptime(raw_to, fmt).date()
            break
        except ValueError:
            continue
    if to_date is None:
        reasons.append("el extracto no trae toDate valido")
    else:
        today = date.today()
        if to_date > today:
            reasons.append("toDate esta en el futuro")
        elif to_date < today - timedelta(days=max_age_days):
            reasons.append(f"el extracto es mas antiguo de {max_age_days} dias")
    # Cualquier fila con accountId (Trade, CashTransaction, CashReport, ...) debe ser
    # de la cuenta esperada: no entra nada de otra cuenta.
    for element in root.iter():
        row_account = (element.attrib.get("accountId") or "").strip().upper()
        if row_account and row_account != expected:
            reasons.append("hay filas de otra cuenta")
            break
    return reasons


def _snapshot_blockers(
    root: ElementTree.Element,
    *,
    expected_account_id: str,
    positions_imported: int,
    position_rows_skipped: int,
    cash_rows_skipped: int,
    cash_imported: int,
    max_age_days: int,
    query_complete_attested: bool,
) -> list[str]:
    """Motivos por los que el extracto NO prueba ser un snapshot completo de la cuenta."""
    reasons = _statement_identity_blockers(
        root, expected_account_id=expected_account_id, max_age_days=max_age_days
    )
    if not query_complete_attested:
        reasons.append(
            "la consulta Flex no esta declarada como completa (sin filtros, todas las secciones)"
        )
    statements = [e for e in root.iter() if _tag_name(e) == "FlexStatement"]
    if len(statements) != 1:
        return reasons
    statement = statements[0]
    raw_to = (statement.attrib.get("toDate") or "").split(";", 1)[0].strip()
    to_date: date | None = None
    for fmt in ("%Y%m%d", "%Y-%m-%d"):
        try:
            to_date = datetime.strptime(raw_to, fmt).date()
            break
        except ValueError:
            continue
    tags = {_tag_name(e) for e in statement.iter()}
    if "OpenPositions" not in tags:
        reasons.append("falta la seccion OpenPositions")
    if "CashReport" not in tags:
        reasons.append("falta la seccion CashReport")
    if not positions_imported:
        reasons.append("el extracto no trae posiciones")
    if position_rows_skipped:
        reasons.append("hay filas de posición omitidas")
    if cash_rows_skipped:
        reasons.append("hay filas de caja omitidas")
    if not cash_imported:
        reasons.append("el extracto no trae saldos de caja")
    if to_date is not None:
        for element in statement.iter():
            if _tag_name(element) != "OpenPosition":
                continue
            raw = (element.attrib.get("reportDate") or "").split(";", 1)[0].strip()
            if raw and raw.replace("-", "") != to_date.strftime("%Y%m%d"):
                reasons.append("hay posiciones con fecha distinta al statement")
                break
    return reasons


def _is_cancel_trade(element: ElementTree.Element) -> bool:
    """Fila Flex que anula una operacion anterior: ``BUY (Ca.)``/``SELL (Ca.)`` o ``TradeCancel``."""
    side = (_attr(element, "buySell") or "").lower()
    kind = (_attr(element, "transactionType", "tradeType") or "").lower()
    return "(ca" in side or kind in {"tradecancel", "fracsharecancel"}


def _cancelled_side(element: ElementTree.Element) -> str | None:
    raw = (_attr(element, "buySell") or "").split("(", 1)[0]
    side = raw.strip().lower()
    if side in {"buy", "bot", "b"}:
        return "buy"
    if side in {"sell", "sold", "s"}:
        return "sell"
    return None


def _find_cancelled_trade(
    db: Session,
    element: ElementTree.Element,
    company: Company,
    file_trades: list[Transaction],
) -> Transaction | None:
    """Operacion original que anula ``element``, o None si no hay UNA sola candidata.

    Si la fila trae ``origTradeID`` se usa tal cual. Si no, deben coincidir empresa,
    sentido, cantidad absoluta, precio y ``ibOrderID`` (cuando ambos lo traen). Con cero
    o varias candidatas no se adivina: se devuelve None y la fila se omite para revision.
    """
    orig_id = _attr(element, "origTradeID")
    quantity = abs(_decimal(_attr(element, "quantity", "shares")))
    price = _decimal(_attr(element, "tradePrice", "price"))
    side = _cancelled_side(element)
    order_id = _attr(element, "ibOrderID")
    pool = [t for t in file_trades if t.company_id == company.id]
    pool += list(
        db.scalars(
            select(Transaction).where(
                Transaction.company_id == company.id,
                Transaction.action.in_(("buy", "sell")),
                *tenant_filters(db, Transaction),
            )
        ).all()
    )
    seen: set[int] = set()
    candidates: list[Transaction] = []
    for trade in pool:
        if id(trade) in seen or trade.action not in ("buy", "sell"):
            continue
        seen.add(id(trade))
        if orig_id and orig_id != "0":
            if trade.external_id == orig_id:
                candidates.append(trade)
            continue
        payload_order = (trade.raw_payload or {}).get("ibOrderID")
        if (
            trade.action == side
            and trade.quantity == quantity
            and trade.price == price
            and (not order_id or not payload_order or order_id == payload_order)
        ):
            candidates.append(trade)
    return candidates[0] if len(candidates) == 1 else None


def _auto_link_journal_after_import(db: Session) -> None:
    """Enlaza decisiones del diario con las operaciones recien importadas (inequivocas)."""
    from app.services.journal_trade_link import auto_link_journal_trades_best_effort

    auto_link_journal_trades_best_effort(db)



def _csv_default_currency(symbol: str, listing_currency: str | None = None) -> str:
    """Divisa de una fila CSV sin columna ``currency``.

    Antes era siempre USD: ``SAN.MC,buy,10,4.12`` quedaba como 4,12 US$. Con
    sufijo de bolsa conocido se usa su divisa (``SUFFIX_QUOTE_UNIT``). Las
    bolsas que cotizan en subunidad (.L peniques, .JO, .TA) siguen en USD:
    no se sabe si el CSV trae peniques o libras. La identidad de la fila
    (fingerprint) no cambia, así que reimportar un CSV antiguo no duplica.
    Si la fila se resolvió por ISIN, manda la divisa del listado verificado.
    """
    listed = canonical_currency_code(listing_currency)
    if listed and listed not in MINOR_UNITS:
        return listed
    if "." not in symbol:
        return "USD"
    unit = SUFFIX_QUOTE_UNIT.get("." + symbol.rsplit(".", 1)[1].upper())
    if unit is None or unit in MINOR_UNITS:
        return "USD"
    return unit


_LOT_ONLY_ATTRS = ("openDateTime", "holdingPeriodDateTime", "originatingOrderID", "originatingTransactionID")


def _is_lot_position(element: ElementTree.Element) -> bool:
    return _tag_name(element) == "OpenPosition" and (_attr(element, "levelOfDetail") or "").upper() == "LOT"


def _lot_key(element: ElementTree.Element) -> tuple[str, str, str, str]:
    return (
        _attr(element, "accountId") or "",
        _attr(element, "conid") or _attr(element, "symbol", "underlyingSymbol") or "",
        (_attr(element, "currency") or "").upper(),
        (_attr(element, "reportDate", "asOfDate") or "").split(";", 1)[0],
    )


def _merge_lot_rows(rows: list[ElementTree.Element]) -> list[ElementTree.Element]:
    """Suma los lotes de una posicion en una fila resumen (cantidad, valor, coste y P/L)."""
    if len(rows) == 1:
        return rows
    fields = ("position", "positionValue", "costBasisPrice", "costBasisMoney", "fifoPnlUnrealized")
    if any(row.get(f) is not None and not _is_number(row.get(f)) for row in rows for f in fields):
        return rows  # la validacion las senala/omite una a una
    quantity = sum((_decimal(_attr(row, "position", "quantity")) for row in rows), Decimal("0"))
    cost = sum(
        (
            _decimal(row.get("costBasisMoney"))
            if row.get("costBasisMoney") is not None
            else _decimal(_attr(row, "position", "quantity")) * _decimal(row.get("costBasisPrice"))
            for row in rows
        ),
        Decimal("0"),
    )
    attrib = {k: v for k, v in rows[0].attrib.items() if k not in _LOT_ONLY_ATTRS}
    attrib["levelOfDetail"] = "SUMMARY"
    attrib["position" if "position" in attrib else "quantity"] = str(quantity)
    if all(row.get("positionValue") is not None for row in rows):
        attrib["positionValue"] = str(sum((_decimal(row.get("positionValue")) for row in rows), Decimal("0")))
    if "costBasisMoney" in attrib or "costBasisPrice" in attrib:
        attrib["costBasisMoney"] = str(cost)
        attrib["costBasisPrice"] = str(cost / quantity) if quantity else "0"
    if all(row.get("fifoPnlUnrealized") is not None for row in rows):
        attrib["fifoPnlUnrealized"] = str(
            sum((_decimal(row.get("fifoPnlUnrealized")) for row in rows), Decimal("0"))
        )
    return [ElementTree.Element(rows[0].tag, attrib)]


# Niveles de detalle de la sección Trades que NO son ejecuciones: IBKR los
# exporta con su propia etiqueta y el importador solo lee <Trade> (ejecución).
_NON_EXECUTION_TRADE_TAGS = {"Order": "orden", "SymbolSummary": "resumen por símbolo", "AssetSummary": "resumen por activo"}


def _trade_level_notice(root: ElementTree.Element) -> str | None:
    """Aviso si la Flex trae operaciones solo a nivel de orden/resumen.

    Una Flex Query con Trades > Options = solo «Orders» exporta ``<Order>`` y
    ninguna fila ``<Trade>``. Antes se importaba con estado ``imported``, cero
    operaciones y sin ningún aviso: las compras y ventas desaparecían en
    silencio. No se importan las órdenes como operaciones porque una
    reimportación posterior a nivel de ejecución las duplicaría.
    """
    tags = {_tag_name(e) for e in root.iter()}
    if "Trade" in tags:
        return None
    found = [label for tag, label in _NON_EXECUTION_TRADE_TAGS.items() if tag in tags]
    if not found:
        return None
    count = sum(1 for e in root.iter() if _tag_name(e) in _NON_EXECUTION_TRADE_TAGS)
    return (
        f"La Flex trae {count} fila(s) de operaciones a nivel de {' y '.join(found)}, pero ninguna "
        "a nivel de ejecución: no se ha importado ninguna compra ni venta. En IBKR, edita la Flex "
        "Query, sección Trades > Options, marca «Execution» y vuelve a importar."
    )


def _collapse_lot_positions(elements: list[ElementTree.Element]) -> list[ElementTree.Element]:
    """Una Flex con «Open Positions: Lot» trae, por posicion, la fila SUMMARY y una
    ``OpenPosition levelOfDetail="LOT"`` por lote. Cada fila sobrescribia la posicion,
    asi que ganaba el ULTIMO lote (10 acciones en dos lotes 6+4 quedaban en 4, con el
    coste de ese lote). Si hay fila resumen, los lotes se ignoran; si solo hay lotes,
    se suman en una fila resumen."""
    summary_keys = {
        _lot_key(e) for e in elements if _tag_name(e) == "OpenPosition" and not _is_lot_position(e)
    }
    lots: dict[tuple[str, str, str, str], list[ElementTree.Element]] = {}
    for element in elements:
        if _is_lot_position(element) and _lot_key(element) not in summary_keys:
            lots.setdefault(_lot_key(element), []).append(element)
    collapsed: list[ElementTree.Element] = []
    for element in elements:
        if not _is_lot_position(element):
            collapsed.append(element)
            continue
        key = _lot_key(element)
        if key in summary_keys or key not in lots:
            continue
        collapsed.extend(_merge_lot_rows(lots.pop(key)))
    return collapsed


_FALLBACK_ID_FIELDS = {
    "Trade": (
        "accountId", "conid", "symbol", "buySell", "quantity", "tradePrice",
        "tradeDate", "dateTime", "currency", "ibCommission",
    ),
    "CashTransaction": (
        "accountId", "conid", "symbol", "type", "amount", "netCash",
        "dateTime", "date", "settleDate", "currency", "description",
    ),
    # Dividendo que llega como acción corporativa (DIV/PD/PI): sin id, cada
    # reimportación lo volvía a apuntar.
    "CorporateAction": (
        "accountId", "conid", "symbol", "type", "amount", "proceeds", "netCash",
        "dateTime", "date", "reportDate", "currency", "description",
    ),
}


def _fallback_key(tag: str, payload) -> list[str]:
    return [tag] + [str(payload.get(field) or "") for field in _FALLBACK_ID_FIELDS[tag]]


def _fallback_external_id(element: ElementTree.Element, counts: dict[str, int]) -> str:
    """Id estable para una fila Flex sin tradeID/transactionID (columna no elegida
    en la query). Sin el, reimportar el mismo extracto duplicaba la operacion o el
    dividendo. Fila economica canonica + ocurrencia: dos ejecuciones identicas en
    el mismo fichero siguen siendo dos."""
    key = _fallback_key(_tag_name(element), element.attrib)
    fingerprint = hashlib.sha256(json.dumps(key).encode()).hexdigest()[:40]
    counts[fingerprint] = counts.get(fingerprint, 0) + 1
    return f"ibkr-xml-{fingerprint}-{counts[fingerprint]}"


def _fallback_already_imported(
    db: Session, element: ElementTree.Element, external_id: str, trade_date: date, adopted: set[int]
) -> bool:
    if db.scalar(
        select(Transaction.id).where(
            Transaction.external_id == external_id, *tenant_filters(db, Transaction)
        )
    ) is not None:
        return True
    # Filas importadas antes de este id se guardaron con external_id NULL y el
    # atributo crudo completo: se adoptan (una por ocurrencia) en vez de duplicarlas.
    key = _fallback_key(_tag_name(element), element.attrib)
    for legacy in db.scalars(
        select(Transaction)
        .where(
            Transaction.external_id.is_(None),
            Transaction.trade_date == trade_date,
            *tenant_filters(db, Transaction),
        )
        .order_by(Transaction.id)
    ):
        if legacy.id in adopted or _fallback_key(_tag_name(element), legacy.raw_payload or {}) != key:
            continue
        adopted.add(legacy.id)
        legacy.external_id = external_id
        return True
    return False


_FLEX_IMPORT_LOCK_NAMESPACE = 0x49424658  # "IBFX"


class IBKRImportService:
    def import_flex_xml(self, db: Session, xml_text: str, **options) -> dict:
        """Importa un Flex Query (ver ``_import_flex_xml``).

        Las fechas con barra se leen con el orden del propio fichero: una Flex
        Query configurada con dd/MM/yyyy fechaba el 05/03 como 3 de mayo y
        omitía el 15/03 por «fecha no reconocida».
        """
        xml_text = _trim_xml_lead(xml_text)
        try:
            root = DefusedElementTree.fromstring(xml_text) if xml_text and xml_text.strip() else None
        except EntitiesForbidden as exc:
            raise IBKRImportError(_XML_ENTITIES_MSG) from exc
        except ElementTree.ParseError:
            root = None
        day_first = _flex_slash_day_first(root) if root is not None else False
        if day_first is None:
            raise IBKRImportError(_MIXED_FLEX_DATES)
        token = _FLEX_SLASH_DAY_FIRST.set(day_first)
        try:
            return self._import_flex_xml(db, xml_text, **options)
        finally:
            _FLEX_SLASH_DAY_FIRST.reset(token)

    def _import_flex_xml(
        self,
        db: Session,
        xml_text: str,
        *,
        reconcile: bool = False,
        expected_account_id: str | None = None,
        reconcile_sources: tuple[str, ...] = ("ibkr_flex",),
        dry_run: bool = False,
        query_complete_attested: bool = False,
        max_statement_age_days: int = 5,
        trades_only: bool = False,
        only_existing_companies: bool = False,
        include_cash_income: bool = False,
    ) -> dict:
        """Importa un Flex Query.

        ``trades_only=True`` (backfill historico): solo se leen las filas ``Trade`` de
        acciones y se escriben como operaciones del libro (idempotente por trade id).
        No toca posiciones, caja, reconcile ni snapshots; con ``dry_run`` hace rollback.
        ``only_existing_companies=True`` omite (y lista) los simbolos sin Company, para no
        crear emisores nuevos. ``include_cash_income=True`` (solo con trades_only) importa
        tambien dividendos, retenciones, intereses y comisiones (CashTransaction) por su id;
        los depositos/retiradas y otros movimientos (cash_misc) se omiten porque alimentan
        el flujo de caja de los snapshots.

        ``reconcile=True`` hace IBKR fuente de verdad: tras importar un extracto
        completo se eliminan las posiciones y saldos de caja que ya no vienen en el
        (las operaciones del libro no se tocan). Solo actua si el extracto trae
        posiciones y ninguna se omitio; un extracto vacio o roto nunca vacia la cartera.

        Contrato de snapshot completo (sin el, se importa en modo merge y NO se borra
        nada; ``reconcile_blocked`` lista los motivos): ``expected_account_id``
        obligatorio, un unico FlexStatement de esa cuenta, ``toDate`` valido y no
        anterior a ``max_statement_age_days``, todas las filas de esa cuenta y con
        fecha del statement, secciones OpenPositions y CashReport presentes sin filas
        omitidas. Solo se borran filas cuyo ``source`` este en ``reconcile_sources``
        (por defecto ``ibkr_flex``) y solo si ``query_complete_attested`` (la consulta
        Flex esta declarada sin filtros y con todas las secciones; el XML no puede
        probarlo). Con ``expected_account_id`` una cuenta/fecha incorrecta se rechaza
        antes de escribir. Lo manual u otras fuentes no se tocan.
        ``dry_run=True`` calcula lo que cerraria y hace rollback de todo.
        """
        # Los errores de fila ("se omite…", "excluye la fila") no bloquean:
        # se importan las filas válidas y se devuelven en row_errors. Solo los
        # errores fatales (XML ilegible, raíz incorrecta) interrumpen.
        parse_errors = validate_flex_xml(xml_text)
        if _PNL_NOT_READY_MESSAGE in parse_errors:
            raise IBKRPnlNotReadyError(_PNL_NOT_READY_MESSAGE)
        fatal_errors = [
            error
            for error in parse_errors
            if "se omite" not in error and "excluye la fila" not in error
        ]
        if fatal_errors:
            raise IBKRImportError(" ".join(fatal_errors))
        row_errors = [error for error in parse_errors if error not in fatal_errors]
        root = DefusedElementTree.fromstring(xml_text)
        if reconcile and not (expected_account_id or "").strip():
            raise IBKRImportError(
                "reconcile exige expected_account_id: sin cuenta esperada no se puede probar que el extracto es completo."
            )
        if expected_account_id and expected_account_id.strip():
            # Cuenta equivocada, varias cuentas o statement antiguo: se rechaza ANTES
            # de escribir nada (tambien en modo merge).
            identity = _statement_identity_blockers(
                root,
                expected_account_id=expected_account_id,
                max_age_days=max_statement_age_days,
            )
            if identity:
                raise IBKRImportError("Extracto Flex rechazado: " + "; ".join(identity) + ".")
        # Dos extractos simultáneos no pueden leer los mismos IDs/hashes
        # como ausentes. Usar un candado de transacción, distinto del lease
        # del conector (que vive en otra conexión y abarca la descarga).
        tenant_id = session_tenant_id(db)
        if tenant_id is not None and db.get_bind().dialect.name == "postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock(:namespace, :tenant_id)"),
                       {"namespace": _FLEX_IMPORT_LOCK_NAMESPACE, "tenant_id": tenant_id})

        # Batch: all external ids referenced by this report, one existence query
        # instead of one per row.
        report_ids = {
            value
            for element in root.iter()
            for key, value in element.attrib.items()
            if key.lower()
            in {"tradeid", "transactionid", "ibexecid", "trxid", "id"}
            and value
        }
        # Una sola consulta: ids ya presentes en operaciones y en cambios de divisa.
        existing_ids = (
            {
                row[0]
                for row in db.execute(
                    union_all(
                        select(Transaction.external_id).where(
                            Transaction.external_id.in_(report_ids),
                            *tenant_filters(db, Transaction),
                        ),
                        select(FxConversion.external_id).where(
                            FxConversion.external_id.in_(report_ids),
                            *tenant_filters(db, FxConversion),
                        ),
                    )
                ).all()
            }
            if report_ids
            else set()
        )
        raw_rows = {row["row_hash"]: row for row in collect_raw_rows(root)}
        raw_present: set[str] = set()
        hashes = list(raw_rows)
        for offset in range(0, len(hashes), 500):
            chunk = hashes[offset : offset + 500]
            raw_present |= {
                found[0]
                for found in db.execute(
                    select(IbkrRawRow.row_hash).where(
                        IbkrRawRow.row_hash.in_(chunk), *tenant_filters(db, IbkrRawRow)
                    )
                ).all()
            }
        raw_rows_stored = 0
        for digest, row in raw_rows.items():
            if digest in raw_present:
                continue
            db.add(IbkrRawRow(**row))
            raw_rows_stored += 1
        raw_rows_already_present = len(raw_present)
        fx_service = PortfolioFXService()
        portfolio = fx_service.ensure_portfolio(db)
        companies: dict[str, Company] = {}
        positions_imported = 0
        valuation_hold_kept: list[str] = []
        cash_imported = 0
        trades_imported = 0
        dividends_imported = 0
        fees_imported = 0
        cash_transactions_imported = 0
        rows_skipped = 0
        unattributed = 0
        imported_company_ids: set[int] = set()
        imported_cash_currencies: set[str] = set()
        position_rows_skipped = 0
        cash_rows_skipped = 0

        trades_already_present = 0
        non_stock_skipped = 0
        unknown_tickers: dict[str, int] = {}
        elements = _collapse_lot_positions(list(root.iter()))
        level_notice = _trade_level_notice(root)
        if level_notice and level_notice not in row_errors:
            row_errors.append(level_notice)
        if trades_only:
            # Primero los Trade: crean los emisores a los que luego se atribuyen
            # los dividendos (orden estable, el resto mantiene su orden).
            elements.sort(key=lambda e: 0 if _tag_name(e) == "Trade" else 1)
        # Las anulaciones se procesan despues de todas las operaciones del extracto,
        # vengan en el orden que vengan, para poder neutralizar a su original.
        elements.sort(key=lambda e: 1 if _tag_name(e) == "Trade" and _is_cancel_trade(e) else 0)
        file_trades: list[Transaction] = []
        fallback_counts: dict[str, int] = {}
        fallback_adopted: set[int] = set()
        trades_cancelled = 0
        cash_misc_skipped = 0
        fx_conversions_imported = 0
        fx_conversions_skipped = 0
        fx_conversions_already_present = 0
        flex_splits: list[dict] = []
        for element in elements:
            tag = _tag_name(element)
            if tag == "Trade" and (_attr(element, "assetCategory") or "").upper() == "CASH":
                # Cambio de divisa: va al libro de divisas, NUNCA al FIFO de
                # acciones (antes EUR.USD se importaba como un valor mas).
                fx_row = parse_fx_trade(element)
                if fx_row is None:
                    fx_conversions_skipped += 1
                elif fx_row["external_id"] and fx_row["external_id"] in existing_ids:
                    fx_conversions_already_present += 1
                else:
                    if fx_row["external_id"]:
                        existing_ids.add(fx_row["external_id"])
                    db.add(FxConversion(**fx_row, raw_payload=dict(element.attrib)))
                    fx_conversions_imported += 1
                if trades_only:
                    non_stock_skipped += 1  # contrato del backfill: no es una accion
                continue
            if tag == "CorporateAction" and (
                (_attr(element, "type", "activityType") or "").upper() in _SHARE_COUNT_CORPORATE_ACTIONS
            ):
                # Split, contrasplit, dividendo en acciones o escisión: cambian
                # el número de acciones y el libro no los aplica solo. Antes se
                # descartaban sin aviso y el FIFO fiscal acababa en sobreventa.
                ca_symbol = _attr(element, "symbol", "underlyingSymbol") or "?"
                ca_type = (_attr(element, "type", "activityType") or "").upper()
                ca_date = _attr(element, "reportDate", "dateTime", "date") or "?"
                split = _flex_split(element, ca_type, ca_symbol)
                if split is not None:
                    # A6: FS/RS con ratio legible se registra como acción corporativa
                    # PENDIENTE al final de la importación (_record_flex_splits).
                    flex_splits.append(split)
                    continue
                notice = (
                    f"Acción corporativa {ca_type} de {ca_symbol} ({ca_date}) no se aplica al "
                    "libro de operaciones: regístrala en Acciones corporativas para que "
                    "el coste y el FIFO fiscal cuadren."
                )
                if notice not in row_errors:
                    row_errors.append(notice)
                continue
            if trades_only and tag != "Trade" and not (include_cash_income and tag == "CashTransaction"):
                continue
            if trades_only and tag == "Trade" and (_attr(element, "assetCategory") or "STK").upper() != "STK":
                # Divisas (EUR.USD), opciones, etc.: no son compras de acciones del libro.
                non_stock_skipped += 1
                continue
            if tag in ("Trade", "OpenPosition") and _is_non_share_row(element):
                # Opciones, futuros, bonos...: cantidad x precio no es su coste
                # (multiplicador 100, precio en % del nominal). El libro y el
                # FIFO fiscal solo llevan acciones y fondos; antes entraban como
                # acciones (1 call a 5 $ = 5 $ de coste en vez de 500 $).
                non_stock_skipped += 1
                category = (_attr(element, "assetCategory") or "?").upper()
                notice = (
                    f"{category} {_attr(element, 'symbol', 'underlyingSymbol') or '?'} no se importa: "
                    "el libro solo lleva acciones y fondos, y en derivados y bonos cantidad × precio "
                    "no es el coste real."
                )
                if notice not in row_errors:
                    row_errors.append(notice)
                continue
            if _flex_symbol_problem(element):
                # validate_flex_xml ya lo devuelve en row_errors.
                rows_skipped += 1
                if tag == "OpenPosition":
                    position_rows_skipped += 1
                continue
            if tag == "OpenPosition":
                symbol = _attr(element, "symbol", "underlyingSymbol")
                if not symbol:
                    rows_skipped += 1
                    position_rows_skipped += 1
                    continue
                if _missing_position_fields(element):
                    rows_skipped += 1
                    position_rows_skipped += 1
                    continue
                raw_quantity = _attr(element, "position", "quantity")
                raw_price = _attr(element, "markPrice", "marketPrice", "price")
                raw_value = _attr(element, "positionValue", "marketValue")
                raw_cost = _attr(element, "costBasisPrice", "costPrice", "avgPrice")
                if any(
                    raw is not None and not _is_number(raw)
                    for raw in (raw_quantity, raw_price, raw_value, raw_cost)
                ) or _flex_position_amount_errors("", element) or _flex_position_pnl_errors("", element):
                    rows_skipped += 1
                    position_rows_skipped += 1
                    continue
                company = self._company(db, companies, symbol, element)
                self._capture_isin(company, element)
                quantity = _decimal(_attr(element, "position", "quantity"))
                market_price = _decimal(_attr(element, "markPrice", "marketPrice", "price"))
                market_value = _decimal(_attr(element, "positionValue", "marketValue"))
                if market_value == 0 and market_price and quantity:
                    market_value = quantity * market_price
                average_cost = _decimal(_attr(element, "costBasisPrice", "costPrice", "avgPrice"))
                position = db.scalar(select(Position).where(Position.company_id == company.id))
                statement_day = _date(_attr(element, "reportDate", "asOfDate"))
                if (
                    position is not None
                    and position.source == "ibkr_flex"
                    and self._statement_is_older(db, position, company, statement_day)
                ):
                    # Extracto mas antiguo que el que ya fijo cantidad y coste:
                    # nunca retrocede.
                    rows_skipped += 1
                    position_rows_skipped += 1
                    continue
                kept_valuation = None
                if position is None:
                    position = Position(company_id=company.id, portfolio_id=portfolio.id)
                    db.add(position)
                elif (
                    position.as_of > statement_day
                    and not position.valuation_hold_reason
                    and position.market_price is not None
                    and position.market_price > 0
                ):
                    # Cotizacion mas reciente que el extracto (refresco de precios):
                    # se conserva; el extracto solo aporta cantidad, coste y caja.
                    # market_price 0 es el centinela «sin valoracion», no una
                    # cotizacion: entonces vale el precio del extracto.
                    kept_valuation = {
                        field: getattr(position, field)
                        for field in (
                            "market_price", "market_value", "market_value_native",
                            "market_value_base", "fx_rate", "as_of", "quantity",
                        )
                    }
                position.quantity = quantity
                position.average_cost = average_cost
                position.market_price = market_price
                position.market_value = market_value
                raw_pnl = _attr(element, "fifoPnlUnrealized", "unrealizedPnl")
                position.unrealized_pnl = _decimal(raw_pnl)
                position.currency = _attr(element, "currency") or company.currency
                position.portfolio_id = portfolio.id
                position.base_currency = portfolio.base_currency
                position.as_of = _date(_attr(element, "reportDate", "asOfDate"))
                position.market_value_native = market_value
                position.cost_basis_native = quantity * average_cost
                if raw_pnl is None and market_price > 0 and average_cost > 0:
                    # Sin G/P explícita, solo derivarla cuando el extracto
                    # acredita una unidad común para precio y coste.
                    quote_unit = currency_key(_attr(element, "currency") or "")
                    cost_units = {
                        currency_key(unit)
                        for field in ("costBasisCurrency", "costBasisMoneyCurrency")
                        if (unit := _attr(element, field)) is not None
                    }
                    native_pnl = market_value - position.cost_basis_native
                    if quote_unit and cost_units == {quote_unit} and abs(native_pnl) <= _MAX_NUMERIC_20_2:
                        position.unrealized_pnl = native_pnl
                rate = fx_service.rate(
                    db,
                    quote_currency=position.currency,
                    base_currency=portfolio.base_currency,
                    as_of=position.as_of,
                    max_age_days=MAX_FX_AGE_DAYS,
                )
                position.fx_rate = rate
                position.market_value_base = market_value * rate if rate is not None else None
                position.cost_basis_base = (
                    position.cost_basis_native * rate if rate is not None else None
                )
                position.unrealized_pnl_base = (
                    position.market_value_base - position.cost_basis_base
                    if position.market_value_base is not None
                    and position.cost_basis_base is not None
                    else None
                )
                position.source = "ibkr_flex"
                position.statement_as_of = statement_day
                if kept_valuation is not None:
                    previous_quantity = kept_valuation.pop("quantity")
                    for field, value in kept_valuation.items():
                        setattr(position, field, value)
                    if position.quantity != previous_quantity:
                        # El valor conservado era de la cantidad vieja: se
                        # recalcula con la cantidad del extracto y la cotizacion
                        # y el FX conservados (nunca cantidad nueva x valor viejo).
                        value_native = position.quantity * position.market_price
                        position.market_value_native = value_native
                        position.market_value = value_native
                        position.market_value_base = (
                            value_native * position.fx_rate if position.fx_rate is not None else None
                        )
                    # El PyG se recalcula con la cotizacion conservada y el coste
                    # nuevo; el unrealized del extracto es de su propia fecha.
                    if position.market_value_native is not None and position.cost_basis_native is not None:
                        position.unrealized_pnl = position.market_value_native - position.cost_basis_native
                    position.unrealized_pnl_base = (
                        position.market_value_base - position.cost_basis_base
                        if position.market_value_base is not None
                        and position.cost_basis_base is not None
                        else None
                    )
                if position.valuation_hold_reason:
                    # El hold no se levanta por una importacion: cantidad y coste
                    # llegan del extracto, la valoracion sigue en suspension y se
                    # declara (el extracto no es un precio post-split verificado
                    # para esta via; liberar exige release_valuation_hold).
                    held_as_of = position.as_of
                    PortfolioLedgerService._blank_valuation(position)
                    position.as_of = held_as_of
                    valuation_hold_kept.append(symbol)
                imported_company_ids.add(company.id)
                positions_imported += 1

            elif tag in ("CashReport", "CashReportCurrency"):
                if _is_cash_summary_row(element):
                    continue
                currency = _attr(element, "currency")
                if not currency:
                    rows_skipped += 1
                    cash_rows_skipped += 1
                    continue
                raw_cash = _attr(element, "endingCash", "cash", "balance")
                if (
                    raw_cash is None
                    or not _is_number(raw_cash)
                    or _exceeds(raw_cash, _MAX_NUMERIC_20_2)
                    or _flex_cash_extra_errors("", element)
                ):
                    # A missing amount is not zero: it would overwrite a real
                    # CashBalance with 0 (same rule as OpenPosition, F377).
                    rows_skipped += 1
                    cash_rows_skipped += 1
                    continue
                raw_cash_date = _attr(element, "reportDate", "asOfDate", "toDate")
                if raw_cash_date is None or not _is_date(raw_cash_date):
                    # A missing/invalid date is never "today": the row is skipped
                    # and the existing CashBalance (amount and as_of) is kept.
                    rows_skipped += 1
                    cash_rows_skipped += 1
                    continue
                cash = db.scalar(select(CashBalance).where(CashBalance.currency == currency))
                cash_day = _date(raw_cash_date)
                if (
                    cash is not None
                    and cash.source == "ibkr_flex"
                    and cash.as_of is not None
                    and cash.as_of > cash_day
                ):
                    # Extracto mas antiguo que el saldo ya guardado: la caja
                    # no retrocede (la misma guarda que las posiciones con
                    # statement_as_of). Sin ella, reimportar un Flex viejo
                    # dejaba la caja fechada dias antes que las posiciones
                    # refrescadas y el total mezclaba dos fotos.
                    rows_skipped += 1
                    cash_rows_skipped += 1
                    continue
                imported_cash_currencies.add(currency)
                if cash is None and abs(_decimal(_attr(element, "endingCash", "cash", "balance"))) < Decimal("0.005"):
                    # Polvo de redondeo (1e-5): no crea una divisa fantasma.
                    continue
                if cash is None:
                    cash = CashBalance(currency=currency)
                    db.add(cash)
                cash.balance = _decimal(_attr(element, "endingCash", "cash", "balance"))
                cash.settled_cash = _decimal(_attr(element, "settledCash", "endingSettledCash"), str(cash.balance))
                cash.interest_rate = _decimal(_attr(element, "interestRate"))
                cash.source = "ibkr_flex"
                cash.as_of = _date(_attr(element, "reportDate", "asOfDate", "toDate"))
                cash_imported += 1

            elif tag == "Trade":
                symbol = _attr(element, "symbol", "underlyingSymbol")
                if not symbol:
                    rows_skipped += 1
                    continue
                raw_qty = _attr(element, "quantity", "shares")
                raw_price = _attr(element, "tradePrice", "price")
                raw_currency = _attr(element, "currency")
                raw_date = _attr(element, "tradeDate", "dateTime", "date")
                if (
                    # Missing quantity/price/currency is not 0/USD: the row is
                    # skipped so a fake cost never enters the FIFO tax ledger.
                    raw_qty is None
                    or raw_price is None
                    or raw_currency is None
                    or (not _is_number(raw_qty))
                    or (not _is_number(raw_price))
                    or _is_negative_number(raw_price)
                    or _flex_trade_amount_errors("", element)
                    # A missing or invalid date is never replaced with today:
                    # the row is skipped (a fabricated trade_date would poison
                    # the FIFO tax ledger).
                    or raw_date is None
                    or not _is_date(raw_date)
                ):
                    rows_skipped += 1
                    if raw_date is None:
                        # Sin fecha el validador no tiene nada que senalar y la fila
                        # desaparecia sin motivo (rows_skipped sin row_errors).
                        row_errors.append(_missing_date_notice("Trade", symbol, element))
                    continue
                external_id = _attr(element, "tradeID", "transactionID", "ibExecID")
                if not external_id:
                    external_id = _fallback_external_id(element, fallback_counts)
                    if _fallback_already_imported(
                        db, element, external_id, _date(raw_date), fallback_adopted
                    ):
                        existing_ids.add(external_id)
                if external_id and external_id in existing_ids:
                    trades_already_present += 1
                    continue
                if _is_cancel_trade(element):
                    cancel_company = self._company_by_symbol(db, symbol, element)
                    original = (
                        _find_cancelled_trade(db, element, cancel_company, file_trades)
                        if cancel_company is not None
                        else None
                    )
                    if original is None:
                        rows_skipped += 1
                        row_errors.append(
                            f"Anulacion {external_id or '?'} de {symbol}: no se localizo una unica operacion "
                            "original, se omite; revisa esa operacion a mano."
                        )
                        continue
                    # La original deja de ser compra/venta (no cuenta en posicion, FIFO ni
                    # diario) y se conserva con su rastro; la anulacion queda como fila propia.
                    original.action = "cancelled"
                    original.raw_payload = {**(original.raw_payload or {}), "cancelled_by": external_id}
                    db.add(
                        Transaction(
                            portfolio_id=portfolio.id,
                            company_id=cancel_company.id,
                            trade_date=_date(_attr(element, "tradeDate", "dateTime", "date")),
                            action="cancel",
                            quantity=abs(_decimal(_attr(element, "quantity", "shares"))),
                            price=_decimal(_attr(element, "tradePrice", "price")),
                            fees=abs(_decimal(_attr(element, "ibCommission", "commission", "fees"))),
                            currency=_attr(element, "currency") or cancel_company.currency,
                            external_id=external_id,
                            raw_payload={**_flex_raw_payload(element), "cancels": original.external_id},
                        )
                    )
                    if external_id:
                        existing_ids.add(external_id)
                    trades_cancelled += 1
                    continue
                lookup_ticker = _flex_ticker(symbol, element)
                if (
                    trades_only
                    and only_existing_companies
                    and lookup_ticker not in companies
                    and db.scalar(select(Company.id).where(Company.ticker == lookup_ticker)) is None
                ):
                    unknown_tickers[lookup_ticker] = unknown_tickers.get(lookup_ticker, 0) + 1
                    continue
                company = self._company(db, companies, symbol, element)
                self._capture_isin(company, element)
                action = self._action(_attr(element, "buySell", "transactionType", "tradeType"))
                quantity = abs(_decimal(_attr(element, "quantity", "shares")))
                transaction = Transaction(
                    portfolio_id=portfolio.id,
                    company_id=company.id,
                    trade_date=_date(_attr(element, "tradeDate", "dateTime", "date")),
                    action=action,
                    quantity=quantity,
                    price=_decimal(raw_price),
                    fees=abs(_decimal(_attr(element, "ibCommission", "commission", "fees"))),
                    currency=raw_currency,
                    external_id=external_id,
                    raw_payload=_flex_raw_payload(element),
                )
                if "/" in raw_date:
                    # La fecha se interpreta con el orden del fichero, no del
                    # servidor. Conservarlo permite contrastar después 03/04
                    # sin cambiar el atributo original ni la fila de auditoría.
                    transaction.raw_payload["_flex_day_first"] = _FLEX_SLASH_DAY_FIRST.get()
                if _decimal(raw_price) == 0:
                    # Precio 0 explícito: permitido, pero visible para revisión.
                    transaction.raw_payload = {**transaction.raw_payload, "review": "precio 0"}
                if external_id:
                    # F364: se registra SOLO tras validar y crear la fila; un id
                    # repetido dentro del XML se importa una vez, y una fila
                    # inválida no oculta a una válida posterior con el mismo id.
                    existing_ids.add(external_id)
                db.add(transaction)
                file_trades.append(transaction)
                trades_imported += 1

            elif tag == "CashTransaction":
                raw_amount = _attr(element, "amount", "netCash", "proceeds")
                raw_currency = _attr(element, "currency")
                raw_date = _attr(element, "dateTime", "date", "tradeDate")
                if (
                    # A missing amount/currency is not 0/USD: the row is skipped.
                    raw_amount is None
                    or raw_currency is None
                    or not _is_number(raw_amount)
                    or _exceeds(raw_amount, _MAX_NUMERIC_20_6)
                    or raw_date is None
                    or not _is_date(raw_date)
                ):
                    rows_skipped += 1
                    if raw_date is None:
                        row_errors.append(
                            _missing_date_notice("CashTransaction", _attr(element, "symbol"), element)
                        )
                    continue
                type_attr = (_attr(element, "type", "transactionType", "activityType") or "").lower()
                amount = _decimal(raw_amount)
                if "withholding" in type_attr or "tax" in type_attr:
                    # Withheld tax arrives as its own CashTransaction with the
                    # gross dividend. Mapping it to cash_misc erased the
                    # discriminator, so the tax report declared the gross and
                    # never credited the retention.
                    action = "withholding"
                elif "dividend" in type_attr or any(
                    token in type_attr
                    for token in (
                        "lieu",
                        "return of capital",
                        "capital return",
                        "lending",
                        "substitute payment",
                    )
                ):
                    # Pagos especiales (payment in lieu, return of capital,
                    # stock lending): llegan al informe como "dividend" para
                    # NO perderse, y allí el detector de tipos originales los
                    # excluye de las sumas ordinarias (revisión manual).
                    action = "dividend"
                elif "interest" in type_attr:
                    action = "interest"
                elif "fee" in type_attr or "commission" in type_attr:
                    action = "fee"
                elif any(token in type_attr for token in ("deposit", "withdrawal", "transfer")):
                    # Un depósito/retirada es un flujo externo, no un ajuste
                    # ambiguo: antes caía en cash_misc y bloqueaba la TWR.
                    action = "deposit" if amount >= 0 else "withdrawal"
                else:
                    action = "cash_misc"
                if trades_only and action in {"cash_misc", "deposit", "withdrawal"}:
                    # Un import de solo operaciones no debe mover caja: el
                    # extracto completo es quien concilia depósitos/retiradas.
                    cash_misc_skipped += 1
                    continue
                external_id = _attr(element, "trxID", "transactionID", "id")
                if not external_id:
                    external_id = _fallback_external_id(element, fallback_counts)
                    if _fallback_already_imported(
                        db,
                        element,
                        external_id,
                        _date(_attr(element, "dateTime", "date", "tradeDate")),
                        fallback_adopted,
                    ):
                        existing_ids.add(external_id)
                if external_id and external_id in existing_ids:
                    continue
                # CashTransaction carries the symbol in most Flex exports. The
                # row used to be written with company_id=None, and the tax
                # report INNER JOINs Company, so every imported dividend and
                # every retention vanished from the filing.
                cash_symbol = _attr(
                    element, "symbol", "underlyingSymbol", "description"
                )
                cash_company = self._company_by_symbol(db, cash_symbol, element)
                if cash_company is None and cash_symbol:
                    unattributed += 1
                transaction = Transaction(
                    portfolio_id=portfolio.id,
                    company_id=cash_company.id if cash_company is not None else None,
                    trade_date=_date(_attr(element, "dateTime", "date", "tradeDate")),
                    action=action,
                    quantity=Decimal("1"),
                    price=amount,
                    fees=Decimal("0"),
                    currency=raw_currency,
                    external_id=external_id,
                    raw_payload=_flex_raw_payload(element),
                )
                if external_id:
                    # F364: se registra SOLO tras validar y crear la fila; un id
                    # repetido dentro del XML se importa una vez, y una fila
                    # inválida no oculta a una válida posterior con el mismo id.
                    existing_ids.add(external_id)
                db.add(transaction)
                if action == "dividend":
                    dividends_imported += 1
                elif action == "fee":
                    fees_imported += 1
                else:
                    cash_transactions_imported += 1

            elif tag == "CorporateAction":
                ca_type = (_attr(element, "type", "activityType") or "").upper()
                if ca_type not in {"DIV", "DIVIDEND", "PD", "PI"}:
                    continue
                action = "dividend"
                external_id = _attr(element, "transactionID", "id")
                if external_id and external_id in existing_ids:
                    continue
                raw_date = _attr(element, "dateTime", "date", "tradeDate")
                if raw_date is None or not _is_date(raw_date):
                    rows_skipped += 1
                    row_errors.append(_missing_date_notice(
                        "CorporateAction", _attr(element, "symbol", "underlyingSymbol"), element, raw_date,
                    ))
                    continue
                if not external_id:
                    external_id = _fallback_external_id(element, fallback_counts)
                    if _fallback_already_imported(
                        db, element, external_id, _date(raw_date), fallback_adopted
                    ):
                        continue
                symbol = _attr(element, "symbol", "underlyingSymbol")
                company_id = None
                if symbol:
                    corp_company = self._company(db, companies, symbol, element)
                    company_id = corp_company.id
                amount = _decimal(_attr(element, "amount", "proceeds", "netCash"))
                transaction = Transaction(
                    portfolio_id=portfolio.id,
                    company_id=company_id,
                    trade_date=_date(_attr(element, "dateTime", "date", "tradeDate")),
                    action=action,
                    quantity=Decimal("1"),
                    price=amount,
                    fees=Decimal("0"),
                    currency=_attr(element, "currency") or "USD",
                    external_id=external_id,
                    raw_payload=_flex_raw_payload(element),
                )
                if external_id:
                    # F364: se registra SOLO tras validar y crear la fila; un id
                    # repetido dentro del XML se importa una vez, y una fila
                    # inválida no oculta a una válida posterior con el mismo id.
                    existing_ids.add(external_id)
                db.add(transaction)
                dividends_imported += 1

        _record_flex_splits(db, flex_splits, row_errors)

        if trades_only:
            db.flush()
            result = {
                "status": "dry_run" if dry_run else "imported",
                "trades_imported": trades_imported,
                "trades_already_present": trades_already_present,
                "trades_cancelled": trades_cancelled,
                "non_stock_skipped": non_stock_skipped,
                "raw_rows_stored": raw_rows_stored,
                "raw_rows_already_present": raw_rows_already_present,
                "fx_conversions_imported": fx_conversions_imported,
                "fx_conversions_skipped": fx_conversions_skipped,
                "fx_conversions_already_present": fx_conversions_already_present,
                "dividends_imported": dividends_imported,
                "fees_imported": fees_imported,
                "cash_transactions_imported": cash_transactions_imported,
                "cash_misc_skipped": cash_misc_skipped,
                "skipped_unknown_tickers": dict(sorted(unknown_tickers.items())),
                "rows_skipped": rows_skipped,
                "row_errors": row_errors,
            }
            if dry_run:
                db.rollback()
            else:
                db.commit()
                _auto_link_journal_after_import(db)
            return result

        positions_closed: list[str] = []
        cash_removed: list[str] = []
        reconcile_blocked: list[str] = []
        if reconcile:
            db.flush()
            reconcile_blocked = _snapshot_blockers(
                root,
                expected_account_id=expected_account_id or "",
                positions_imported=positions_imported,
                position_rows_skipped=position_rows_skipped,
                cash_rows_skipped=cash_rows_skipped,
                cash_imported=cash_imported,
                max_age_days=max_statement_age_days,
                query_complete_attested=query_complete_attested,
            )
            if not reconcile_blocked:
                allowed = set(reconcile_sources)
                # Carga en lote de las empresas de las posiciones obsoletas
                # (antes: db.get por posición). Mantiene el orden y el resultado.
                stale_positions = [
                    stale for stale in db.scalars(select(Position)).all()
                    if stale.company_id not in imported_company_ids and stale.source in allowed
                ]
                stale_company_ids = {stale.company_id for stale in stale_positions}
                stale_companies: dict[int, Company] = {
                    c.id: c for c in db.scalars(select(Company).where(Company.id.in_(stale_company_ids))).all()
                }
                for stale in stale_positions:
                    company = stale_companies.get(stale.company_id)
                    positions_closed.append(company.ticker if company else str(stale.company_id))
                    if not dry_run:
                        db.delete(stale)
                for stale_cash in db.scalars(select(CashBalance)).all():
                    if stale_cash.currency not in imported_cash_currencies and stale_cash.source in allowed:
                        cash_removed.append(stale_cash.currency)
                        if not dry_run:
                            db.delete(stale_cash)
            db.flush()
            if dry_run:
                db.rollback()
                return {
                    "status": "dry_run",
                    "would_close_positions": sorted(positions_closed),
                    "would_remove_cash": sorted(cash_removed),
                    "reconcile_blocked": reconcile_blocked,
                    "positions_in_statement": positions_imported,
                    "cash_in_statement": cash_imported,
                }

        if dry_run:
            # Contrato: dry_run NUNCA confirma. Antes solo lo respetaban trades_only
            # y reconcile=True; la ruta normal (reconcile=False) seguia hasta
            # capture() y db.commit(), escribiendo posiciones, caja y foto.
            db.flush()
            db.rollback()
            return {
                "status": "dry_run",
                "would_close_positions": [],
                "would_remove_cash": [],
                "reconcile_blocked": reconcile_blocked,
                "positions_in_statement": positions_imported,
                "cash_in_statement": cash_imported,
                "trades_in_statement": trades_imported,
                "raw_rows_would_store": raw_rows_stored,
                "row_errors": row_errors,
            }

        from app.services.portfolio_snapshot_service import PortfolioSnapshotService

        # SessionLocal usa autoflush=False: sin flush las filas importadas no se ven.
        db.flush()
        observation_dates = [
            position.as_of for position in db.scalars(select(Position)).all()
        ] + [cash.as_of for cash in db.scalars(select(CashBalance)).all()]
        snapshot = PortfolioSnapshotService().capture(
            db,
            as_of=max(observation_dates, default=date.today()),
            source="ibkr_flex",
        )
        from app.services.ibkr_cost_reconciliation import reconcile_ibkr_costs

        checked_positions = list(db.scalars(select(Position)).all())
        cost_checks = reconcile_ibkr_costs(db, checked_positions)
        cost_review_required = sorted(
            p.company.ticker for p in checked_positions
            if cost_checks.get(p.id, {}).get("status") == "review_required"
        )
        raw_rows_pruned = _prune_raw_rows_safely(db)
        db.commit()
        _auto_link_journal_after_import(db)
        # market_prices solo acumula hacia adelante: las companias que la
        # importacion estrena en cartera no tienen pasado. Backfill de ~1 ano
        # en segundo plano, una compania por tarea; la cola nunca rompe una
        # importacion ya confirmada.
        price_backfills_enqueued = 0
        try:
            from app.services.market_close_sync import enqueue_price_backfills

            # Escalonado interno: N companias nuevas no disparan N llamadas
            # simultaneas contra Yahoo (delay incremental por tarea).
            price_backfills_enqueued = enqueue_price_backfills(
                db,
                imported_company_ids,
                tenant_id=(
                    db.info["tenant_id"]
                    if type(db.info.get("tenant_id")) is int
                    else None
                ),
                user_id=str(db.info["user_id"]) if db.info.get("user_id") else None,
            )
        except Exception:  # noqa: BLE001 - cola caida: la importacion ya es valida
            db.rollback()
        # Señal DCA en segundo plano de lo que la importación estrena (solo lo
        # nunca evaluado: la sincronización diaria no repite la cartera entera).
        from app.services.dca_on_add import enqueue_dca_for_new_tracked

        enqueue_dca_for_new_tracked(db)
        return {
            "status": "imported",
            "price_backfills_enqueued": price_backfills_enqueued,
            "positions_imported": positions_imported,
            "valuation_hold_kept": valuation_hold_kept,
            "cost_review_required": cost_review_required,
            "cash_imported": cash_imported,
            "trades_imported": trades_imported,
            "raw_rows_stored": raw_rows_stored,
            "raw_rows_already_present": raw_rows_already_present,
            "raw_rows_pruned": raw_rows_pruned,
            "fx_conversions_imported": fx_conversions_imported,
            "fx_conversions_skipped": fx_conversions_skipped,
            "trades_cancelled": trades_cancelled,
            "dividends_imported": dividends_imported,
            "fees_imported": fees_imported,
            "cash_transactions_imported": cash_transactions_imported,
            "rows_skipped": rows_skipped,
            "unattributed_cash_rows": unattributed,
            "row_errors": row_errors,
            "positions_closed": sorted(positions_closed),
            "cash_removed": sorted(cash_removed),
            "reconcile_blocked": reconcile_blocked,
            "portfolio_snapshot_id": snapshot.id,
        }

    @staticmethod
    def _statement_is_older(db: Session, position: Position, company: Company, statement_day: date) -> bool:
        """True si el extracto es anterior al que ya fijo cantidad y coste.

        Con ``statement_as_of`` se compara directamente. Las filas heredadas
        (NULL) no tienen fecha propia y ``as_of`` es la de la COTIZACION (puede
        ir por delante del extracto), asi que no se usa. Se busca evidencia
        independiente de que los datos ya son posteriores al extracto: una
        operacion de esa empresa con fecha posterior (la cantidad del extracto
        no la incluye) o una fila cruda OpenPosition de un extracto posterior.
        Sin esa evidencia no se puede probar que sea mas antiguo y se importa;
        la fila queda fechada y desde entonces la guarda es exacta.
        """
        if position.statement_as_of is not None:
            return position.statement_as_of > statement_day
        later_trade = db.scalar(
            select(Transaction.id)
            .where(
                Transaction.company_id == company.id,
                Transaction.trade_date > statement_day,
                *tenant_filters(db, Transaction),
            )
            .limit(1)
        )
        if later_trade is not None:
            return True
        later_raw = db.scalar(
            select(IbkrRawRow.id)
            .where(
                IbkrRawRow.symbol == company.ticker,
                IbkrRawRow.path.in_(["OpenPosition", "OpenPositions/OpenPosition"]),
                IbkrRawRow.report_date > statement_day,
                *tenant_filters(db, IbkrRawRow),
            )
            .limit(1)
        )
        return later_raw is not None

    @staticmethod
    def _company_by_symbol(
        db: Session, symbol: str | None, element: ElementTree.Element | None = None,
    ) -> Company | None:
        """Resolve a Flex symbol to a Company, tolerating broker suffixes.

        Flex reports ``AAPL``, ``AAPL.US``, ``SAN.MC`` or a free-text
        ``description``; only the bare local ticker is a Company.ticker.
        """
        from app.services.listing_identity import reviewed_listing

        isin = ((_attr(element, "isin") if element is not None else None) or "").strip().upper()
        listing = reviewed_listing(isin)
        if listing is not None:
            # An ISIN-verified listing (Basic-Fit BFIT -> BFIT.AS) never falls
            # back to its bare homonym (the US ticker BFIT).
            return db.scalar(select(Company).where(Company.ticker == listing.ticker))
        if not symbol:
            return None
        text = str(symbol).strip()
        if not text:
            return None
        candidates = [text]
        for separator in (".", " ", "/"):
            if separator in text:
                candidates.append(text.split(separator, 1)[0])
        upper = {candidate.upper() for candidate in candidates if candidate}
        if not upper:
            return None
        rows = db.scalars(select(Company).where(Company.ticker.in_(sorted(upper)))).all()
        if not rows:
            return None
        # Same ISIN first, then the exact symbol, then the bare-prefix fallback.
        return min(
            rows,
            key=lambda c: (
                0 if isin and (c.isin or "").upper() == isin else 1,
                0 if c.ticker == text.upper() else 1,
                c.ticker,
            ),
        )

    def import_ibkr_csv(self, db: Session, csv_text: str) -> dict:
        """Importa operaciones desde un CSV de actividad de IBKR.

        Formato: cabecera con symbol, action, quantity, price y date (más
        fees y currency opcionales) + una fila por operación. Las filas
        inválidas se omiten y se describen en ``row_errors`` en español;
        los errores fatales (cabecera ausente, fichero vacío) lanzan
        :class:`IBKRImportError`.
        """
        from app.services.listing_identity import ambiguous_bare_symbol, reviewed_listing
        from app.services.portfolio_ledger_service import PortfolioLedgerService

        errors = validate_ibkr_csv(csv_text)
        fatal_errors = [error for error in errors if not error.startswith("Fila ")]
        if fatal_errors:
            raise IBKRImportError(" ".join(fatal_errors))
        row_errors = [error for error in errors if error.startswith("Fila ")]
        bad_lines = {int(error.split(" ")[1]) for error in row_errors if error.split(" ")[1].isdigit()}

        numbered_rows = _numbered_csv_rows(csv_text)
        data_rows = [row for _, row in numbered_rows]
        mapping = _map_csv_columns(data_rows[0])
        assert mapping is not None  # garantizado por validate_ibkr_csv
        delimiter = _csv_delimiter(csv_text.strip())
        decimal_comma = delimiter == ";"
        day_first = _csv_slash_day_first(
            [row[mapping["date"]] for row in data_rows[1:] if mapping["date"] < len(row)],
            delimiter,
        )
        assert day_first is not None  # garantizado por validate_ibkr_csv

        def _num(text: str) -> Decimal:
            return _csv_decimal(text, decimal_comma=decimal_comma)

        def _day(text: str) -> date:
            parsed = _csv_date_value(text, bool(day_first))
            if parsed is None:  # pragma: no cover - validate_ibkr_csv ya la omitio
                raise IBKRImportError(f"Fecha no interpretable: {text!r}.")
            return parsed
        ledger = PortfolioLedgerService()
        # Descarga historica del BCE ANTES de las filas y fuera de cualquier
        # savepoint (el ``begin_nested`` de cada fila): aunque el backfill ya
        # escribe con una sesion propia que nunca confirma la del importador,
        # calentar aqui el rango completo evita descargas dentro del bucle.
        # Los pares (divisa, desde) son EXACTAMENTE los que el bucle pedira:
        #  - la divisa EFECTIVA de cada fila: la del listado verificado por
        #    ISIN si lo hay (no la adivinada solo por simbolo) y su fecha;
        #  - la divisa y fecha de las patas buy/sell YA guardadas de esas
        #    companias, que ``rebuild_position`` reproduce al asentar la fila
        #    nueva (sin esto, una pata vieja sin tipo provocaba una descarga
        #    dentro del savepoint).
        warm: dict[str, set[date]] = {}

        def _warm_add(currency: str | None, day: date | None) -> None:
            if not currency or day is None:
                return
            code = canonical_currency_code(currency)
            if not code or code == "EUR":
                return
            warm.setdefault(code, set()).add(day)

        warm_tickers: set[str] = set()
        for raw in data_rows[1:]:
            def _raw(name: str) -> str:
                position = mapping.get(name)
                if position is None or position >= len(raw):
                    return ""
                return raw[position].strip()

            warm_symbol = _raw("symbol").upper()
            warm_listing = reviewed_listing(_raw("isin"))
            warm_tickers.add(warm_listing.ticker if warm_listing is not None else warm_symbol)
            warm_text = _raw("date")
            _warm_add(
                _raw("currency")
                or _csv_default_currency(
                    warm_symbol, warm_listing.currency if warm_listing is not None else None
                ),
                _csv_date_value(warm_text, bool(day_first)) if warm_text else None,
            )
        if warm_tickers:
            prior_legs = db.execute(
                select(
                    Transaction.currency,
                    func.min(Transaction.trade_date),
                    func.max(Transaction.trade_date),
                )
                .join(Company, Transaction.company_id == Company.id)
                .where(
                    Company.ticker.in_(warm_tickers),
                    Transaction.action.in_(["buy", "sell"]),
                    *tenant_filters(db, Transaction),
                )
                .group_by(Transaction.currency)
            ).all()
            for prior_currency, first_day, last_day in prior_legs:
                _warm_add(prior_currency, first_day)
                _warm_add(prior_currency, last_day)
        if warm:
            warm_base = ledger.fx.ensure_portfolio(db).base_currency
            for warm_code, warm_days in warm.items():
                ledger.ensure_historical_fx(
                    db,
                    currencies={warm_code},
                    base_currency=warm_base,
                    since=min(warm_days),
                    through=max(warm_days),
                    dates=warm_days,
                )
        trades_imported = 0
        duplicate_trades = 0
        occurrences: Counter[str] = Counter()
        legacy_occurrences: Counter[str] = Counter()
        legacy_reimport_blocked = 0
        has_rows_without_id = False
        rows_skipped = len(bad_lines)
        # Se reproduce de la fecha mas antigua a la mas nueva: un export con lo
        # mas reciente primero evaluaria la venta antes de su compra y el libro
        # la rechazaria. sorted() es estable; con la misma fecha las compras van
        # antes que las ventas (el CSV no trae hora, y una venta sin compra
        # previa el libro la rechaza igualmente). `line_number` sigue siendo la
        # linea ORIGINAL del fichero para row_errors.
        def _row_sort_key(item: tuple[int, list[str]]) -> tuple[str, int, int]:
            line_no, raw = item
            date_pos = mapping.get("date")
            action_pos = mapping.get("action")
            try:
                day = _day(raw[date_pos].strip()).isoformat() if date_pos is not None else "9999-12-31"
            except Exception:  # noqa: BLE001 - las filas invalidas ya estan en bad_lines
                day = "9999-12-31"
            kind = (
                _csv_trade_action(raw[action_pos])
                if action_pos is not None and action_pos < len(raw)
                else None
            )
            return (day, 0 if kind == "buy" else 1, line_no)

        for line_number, row in sorted(numbered_rows[1:], key=_row_sort_key):
            if line_number in bad_lines:
                continue
            def _cell(name: str) -> str:
                position = mapping.get(name)
                if position is None or position >= len(row):
                    return ""
                return row[position].strip()

            symbol = _cell("symbol").upper()
            action = _csv_trade_action(_cell("action"))
            if action is None:
                # La validación anterior ya marca y omite estas filas.
                continue
            level = _cell("level_of_detail").upper()
            if level and level != "EXECUTION":
                # La Flex Query con «Orders» o «Symbol Summary» marcados exporta,
                # además de cada ejecución, una fila por orden y otra de resumen
                # con la misma cantidad: importarlas duplicaba la compra.
                rows_skipped += 1
                notice = (
                    f"Filas con LevelOfDetail {level} omitidas: solo se importan las "
                    "ejecuciones (EXECUTION); las órdenes y los resúmenes repiten sus cantidades."
                )
                if notice not in row_errors:
                    row_errors.append(notice)
                continue
            category = _cell("asset_category").upper()
            multiplier = _cell("multiplier")
            if category in _CSV_NON_SHARE_ASSET_CATEGORIES or (
                multiplier and _is_number(multiplier) and _num(multiplier) != 1
            ):
                # Opciones, futuros, bonos, divisas...: cantidad x precio no es
                # su coste (multiplicador 100, precio en % del nominal). Antes
                # entraban como acciones, igual que en el Flex XML (#3877).
                rows_skipped += 1
                row_errors.append(
                    f"Fila {line_number} del CSV ({symbol}): {category or 'contrato con multiplicador'} "
                    "no se importa: el libro solo lleva acciones y fondos, y en derivados, bonos y "
                    "divisas cantidad × precio no es el coste real."
                )
                continue
            # Provider IDs share identity with Flex XML. Without one, use the
            # canonical economic row plus occurrence count, preserving two
            # identical fills in one file while making replay/reordering safe.
            row_currency = canonical_currency_code(_cell("currency"))
            # Solo la huella conserva las mayúsculas históricas. Cambiarla
            # duplicaría compras ya importadas como GBP en vez de GBp.
            values = [symbol, action, str(abs(_num(_cell("quantity")).normalize())),
                      str(_num(_cell("price")).normalize()),
                      _day(_cell("date")).isoformat(),
                      str(abs(_num(_cell("fees")).normalize())) if _cell("fees") else "0",
                      row_currency.upper() or "USD"]
            fingerprint = hashlib.sha256(json.dumps(values).encode()).hexdigest()
            occurrences[fingerprint] += 1
            has_rows_without_id |= not bool(_cell("external_id"))
            external_id = _cell("external_id") or f"ibkr-csv-{fingerprint}-{occurrences[fingerprint]}"
            if len(external_id) > 120:
                rows_skipped += 1
                row_errors.append(f"Fila {line_number} del CSV: identificador de operación demasiado largo.")
                continue
            stored_currency = db.scalar(
                select(Transaction.currency).where(
                    Transaction.external_id == external_id,
                    *tenant_filters(db, Transaction),
                )
            )
            if stored_currency is not None:
                if row_currency and currency_key(row_currency) != currency_key(stored_currency):
                    rows_skipped += 1
                    row_errors.append(
                        f"Fila {line_number} del CSV ({symbol}): la operación ya figura en "
                        f"{stored_currency}, pero el fichero indica {row_currency}. "
                        "No se duplica ni se modifica. Revisa la unidad de la operación guardada."
                    )
                    continue
                duplicate_trades += 1
                continue
            if not _cell("external_id"):
                # Before _csv_decimal, cells with a decimal comma were stored
                # with corrupted values (12,50 -> 1250) under THAT fingerprint.
                # Re-importing the same file would insert a corrected twin of a
                # row already in the ledger. If the legacy identity exists, the
                # row is blocked with an explanation and nothing is mutated.
                legacy_candidates: list[list[str]] = []
                for legacy_values in (
                    _legacy_csv_values(symbol, action, _cell),
                    _semicolon_v1_csv_values(symbol, action, _cell) if decimal_comma else None,
                ):
                    if (
                        legacy_values is not None
                        and legacy_values != values
                        and legacy_values not in legacy_candidates
                    ):
                        legacy_candidates.append(legacy_values)
                legacy_hit = False
                for legacy_values in legacy_candidates:
                    legacy_fp = hashlib.sha256(json.dumps(legacy_values).encode()).hexdigest()
                    legacy_occurrences[legacy_fp] += 1
                    legacy_id = f"ibkr-csv-{legacy_fp}-{legacy_occurrences[legacy_fp]}"
                    legacy_hit |= db.scalar(
                        select(Transaction.id).where(
                            Transaction.external_id == legacy_id,
                            *tenant_filters(db, Transaction),
                        )
                    ) is not None
                if legacy_hit:
                    rows_skipped += 1
                    legacy_reimport_blocked += 1
                    row_errors.append(
                        f"Fila {line_number} del CSV: ya existe una operacion importada antes con "
                        "esta misma fila leida con decimales corruptos (coma decimal) o con la "
                        "fecha dd/mm leida como mm/dd. No se duplica ni se modifica; revisa y "
                        "corrige la operacion existente a mano."
                    )
                    continue
            # An ISIN column routes a reviewed listing (Basic-Fit «BFIT» ->
            # BFIT.AS) to its own company, never to the bare US homonym. The
            # fingerprint above keeps the broker symbol so re-imports dedupe.
            listing = reviewed_listing(_cell("isin"))
            if listing is None and not _cell("isin"):
                homonym = ambiguous_bare_symbol(symbol, _cell("currency"))
                if homonym is not None:
                    # «BFIT» en EUR sin ISIN: Basic-Fit o el BFIT de EE. UU.
                    # No se adivina; la fila queda para revisión.
                    rows_skipped += 1
                    row_errors.append(
                        f"Fila {line_number} del CSV: «{symbol}» en {homonym.currency} sin ISIN, "
                        f"pendiente de revisión: puede ser {homonym.name} ({homonym.ticker}) o "
                        f"el {symbol} de EE. UU. Añade la columna ISIN ({homonym.isin} para "
                        f"{homonym.name}) o usa el símbolo {homonym.ticker}."
                    )
                    continue
            try:
                with db.begin_nested():
                    if listing is not None:
                        if row_currency and currency_key(row_currency) != currency_key(listing.currency):
                            raise IBKRImportError("la divisa contradice el listado verificado por ISIN")
                        self._reconcile_reviewed_listing(
                            ledger.ensure_company(db, listing.ticker, listing.name), listing
                        )
                    transaction = ledger.create_transaction(
                        db,
                        ticker=listing.ticker if listing is not None else symbol,
                        action=action,
                        quantity=abs(_num(_cell("quantity"))),
                        price=_num(_cell("price")),
                        trade_date=_day(_cell("date")),
                        fees=abs(_num(_cell("fees"))) if _cell("fees") else Decimal("0"),
                        currency=row_currency or _csv_default_currency(
                            symbol, listing.currency if listing is not None else None
                        ),
                    )
                    transaction.external_id = external_id
                    transaction.raw_payload = {**transaction.raw_payload, "source": "ibkr_csv", "identity": "provider" if _cell("external_id") else "canonical_occurrence"}
                    db.flush()
                    trades_imported += 1
            except IntegrityError:
                # A concurrent identical upload won the unique (tenant, external_id)
                # race. The savepoint also restores its position rebuild.
                if db.scalar(
                    select(Transaction.id).where(
                        Transaction.external_id == external_id,
                        *tenant_filters(db, Transaction),
                    )
                ) is None:
                    raise
                duplicate_trades += 1
            except ValueError as exc:
                rows_skipped += 1
                row_errors.append(
                    f"Fila {line_number} del CSV ({symbol}): no se pudo registrar "
                    f"({exc}). Revisa los valores de la fila."
                )
        identity_warning = None
        if has_rows_without_id:
            identity_warning = (
                "CSV sin identificador de operación: se comparan símbolo, acción, cantidad, "
                "precio, fecha, comisión y divisa, conservando las repeticiones del archivo. "
                "Dos archivos parciales con operaciones idénticas no se pueden distinguir; "
                "usa tradeID para importarlos sin ambigüedad."
            )
        db.commit()
        _auto_link_journal_after_import(db)
        return {
            "status": "imported",
            "trades_imported": trades_imported,
            "duplicate_trades": duplicate_trades,
            "legacy_reimport_blocked": legacy_reimport_blocked,
            "identity_warning": identity_warning,
            "rows_skipped": rows_skipped,
            "row_errors": row_errors,
        }

    def _company(
        self, db: Session, cache: dict[str, Company], symbol: str,
        element: ElementTree.Element | None = None,
    ) -> Company:
        from app.services.listing_identity import reviewed_listing, same_venue

        isin = ((_attr(element, "isin") if element is not None else None) or "").strip().upper()
        listing = reviewed_listing(isin)
        ticker = listing.ticker if listing else symbol.upper().strip()
        # ISIN precedes the broker symbol, but multiple listings of an issuer
        # must not be collapsed by ISIN alone.
        currency = ((_attr(element, "currency") if element is not None else None) or "").strip().upper()
        exchange = ((_attr(element, "listingExchange") if element is not None else None) or "UNKNOWN").strip()
        if listing and not same_venue(listing, exchange):
            raise IBKRImportError("La plaza Flex es distinta o ambigua para el ISIN verificado.")
        if listing and currency and currency != listing.currency:
            raise IBKRImportError("La divisa Flex contradice el listado verificado por ISIN.")
        if ticker in cache:
            cached = cache[ticker]
            if isin and cached.isin and cached.isin != isin:
                raise IBKRImportError("El símbolo Flex coincide con otro ISIN; requiere revisión manual.")
            if listing and (cached.currency != listing.currency or cached.exchange != listing.exchange):
                raise IBKRImportError("El listado en caché contradice la identidad verificada; revisión manual.")
            return cached
        company = db.scalar(select(Company).where(Company.ticker == ticker))
        if company is not None and isin and company.isin and company.isin != isin:
            raise IBKRImportError("El símbolo Flex coincide con otro ISIN; requiere revisión manual.")
        if company is None:
            company = Company(
                ticker=ticker,
                name=listing.name if listing else ticker,
                exchange=listing.exchange if listing else exchange,
                currency=listing.currency if listing else currency,
                isin=isin or None,
                sector="Unknown",
                industry="Unknown",
                company_type="imported_holding",
                valuation_model="unassigned",
                special_sources=["IBKR"],
                special_risks=[],
                factor_tags=[],
            )
            db.add(company)
            db.flush()
        cache[ticker] = company
        # A verified listing must never be enriched using its bare US homonym.
        if listing:
            self._reconcile_reviewed_listing(company, listing)
            return company
        # Enriquecer el placeholder con el nombre real desde las APIs de datos.
        # nosemgrep: gerarai-broad-except-pass -- enriquecimiento opcional; nunca bloquea el import
        try:
            from app.services.company_enrichment_service import CompanyEnrichmentService

            # SAVEPOINT: si el enriquecimiento falla tras un flush erróneo, se
            # deshace solo él; el import conserva lo ya escrito y la sesión no
            # queda en PendingRollback para las filas siguientes.
            with db.begin_nested():
                CompanyEnrichmentService().enrich(db, company)
        except Exception:  # noqa: BLE001 — nunca bloquear el import por el enriquecimiento
            pass
        return company

    @staticmethod
    def _reconcile_reviewed_listing(company: Company, listing) -> None:
        """Align an existing row with the ISIN-verified listing, or fail.

        The ficha, the search box and thesis generation create ``BFIT.AS`` as a
        stub (exchange UNKNOWN, currency USD) and Finnhub later labels it
        «NYSE EURONEXT - EURONEXT AMSTERDAM». Such a placeholder row (no ISIN,
        placeholder or Amsterdam exchange, USD/EUR) is corrected to the verified
        identity instead of rejecting the whole Flex file. A row that names
        another venue or currency is a real conflict and still fails.
        """
        from app.services.listing_identity import PLACEHOLDER_EXCHANGES, same_venue

        exchange = (company.exchange or "").strip().upper()
        currency = (company.currency or "").strip().upper()
        venue_ok = same_venue(listing, exchange)
        if not company.isin:
            placeholder = exchange in PLACEHOLDER_EXCHANGES or venue_ok
            if not placeholder or currency not in {"", "USD", listing.currency}:
                raise IBKRImportError("El listado existente contradice la identidad verificada; revisión manual.")
            company.isin = listing.isin
        elif not venue_ok or currency != listing.currency:
            raise IBKRImportError("El listado existente contradice la identidad verificada; revisión manual.")
        company.exchange = listing.exchange
        company.currency = listing.currency

    @staticmethod
    def _capture_isin(company: Company, element: ElementTree.Element) -> None:
        """Rellena ``Company.isin`` desde el Flex XML (atributo ``isin``).

        Solo se escribe cuando el valor está vacío: un ISIN nunca se pisa con
        otro distinto (un conflicto indicaría símbolo reutilizado y se deja
        para revisión manual en vez de mezclar valores).
        """
        isin = (_attr(element, "isin") or "").strip().upper()
        if isin and len(isin) == 12 and not company.isin:
            company.isin = isin

    def _action(self, value: str | None) -> str:
        normalized = (value or "").strip().lower()
        if normalized in {"buy", "bot", "b"}:
            return "buy"
        if normalized in {"sell", "sold", "s"}:
            return "sell"
        return normalized or "trade"
