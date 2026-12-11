"""Official BLS CPI-U effects from release spreadsheets 6 and 7."""
from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO
from zipfile import BadZipFile, ZipFile

import httpx
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from app.services.public_fetch import fetch_public_url_async

BASE_URL = "https://www.bls.gov/cpi/tables/supplemental-files/"
MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_BYTES = 512 * 1024
MAX_EXPANDED_BYTES = 6 * 1024 * 1024
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
CATEGORIES = {
    "Food": "food",
    "Energy": "energy",
    "All items less food and energy": "core",
    "Shelter": "shelter",
}


# OpenPyXL may open the ZIP successfully and only decode worksheet cells
# when iterated. Normalize expected workbook errors on both paths.
_WORKBOOK_ERRORS = (BadZipFile, InvalidFileException, OSError, ValueError, KeyError, IndexError, SyntaxError)


class CpiEffectsError(Exception):
    """The official effects table is missing or cannot be verified."""


# Admitted synthetic variants of the effect header month ("June", "July",
# "Sept."): map only those variants to the 3-letter form used for the expected
# text. The variants come from the synthetic contract fixtures; no real BLS
# file is claimed to use them. The expected header (adjustment, both months,
# both years) stays strict.
_MONTH_VARIANTS = re.compile(r"\b(June|July|Sept)\b")
_SHORT = {"June": "Jun", "July": "Jul", "Sept": "Sep"}


def _normalize_effect_header(cell: object) -> str:
    return _MONTH_VARIANTS.sub(lambda m: _SHORT[m.group(1)], str(cell).replace(".", ""))


def _monthly_label(period: date) -> str:
    return f"{MONTHS[period.month - 1][:3]} {period.year}"


def parse_effects(data: bytes, period: date, table: int) -> dict[str, Decimal | None]:
    if len(data) > MAX_BYTES or table not in (6, 7):
        raise CpiEffectsError("archivo o tabla fuera de límites")
    try:
        with ZipFile(BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > 64 or sum(p.file_size for p in entries) > MAX_EXPANDED_BYTES:
                raise CpiEffectsError("tamaño expandido inesperado")
        book = load_workbook(BytesIO(data), read_only=True, data_only=True, keep_links=False)
    except _WORKBOOK_ERRORS as exc:
        raise CpiEffectsError("XLSX del BLS ilegible") from exc
    try:
        if len(book.worksheets) != 1:
            raise CpiEffectsError("estructura XLSX del BLS inesperada")
        sheet = book.worksheets[0]
        try:
            rows = list(sheet.iter_rows(max_row=450, max_col=5, values_only=True))
        except _WORKBOOK_ERRORS as exc:
            raise CpiEffectsError("hoja XLSX del BLS ilegible") from exc
        if len(rows) < 8:
            raise CpiEffectsError("hoja XLSX del BLS sin encabezados o filas de datos")
        horizon = "1-month" if table == 6 else "12-month"
        month = f"{MONTHS[period.month - 1]} {period.year}"
        title = f"Table {table}. Consumer Price Index for All Urban Consumers (CPI-U): U.S. city average, by expenditure category, {month}, {horizon} analysis table"
        if rows[0][1] != title or rows[3][1] != "Expenditure category":
            raise CpiEffectsError("tabla/mes de CPI-U no confirmado")
        earlier = (period - timedelta(days=1)).replace(day=1) if table == 6 else period.replace(year=period.year - 1)
        adjustment = "Seasonally adjusted" if table == 6 else "Unadjusted"
        effect = _normalize_effect_header(rows[4][4])
        expected = f"{adjustment} effect on All Items\n{_monthly_label(earlier)}-\n{_monthly_label(period)}(1)"
        if effect != expected:
            raise CpiEffectsError("columna oficial de efectos/ajuste/periodo no confirmada")
        out: dict[str, Decimal | None] = {}
        for _, name, _, _, value in rows[7:]:
            if not isinstance(name, str) or name not in CATEGORIES:
                continue
            key = CATEGORIES[name]
            if key in out:
                raise CpiEffectsError("categoría duplicada")
            if value in (None, "", "–", "—", "-"):
                out[key] = None
            elif type(value) in (int, float) and (number := Decimal(str(value))).is_finite():
                out[key] = number
            else:
                raise CpiEffectsError("efecto no numérico")
        if out.keys() != set(CATEGORIES.values()):
            raise CpiEffectsError("faltan categorías en la publicación")
        return out
    finally:
        book.close()


def file_url(period: date, table: int) -> str:
    return f"{BASE_URL}news-release-table{table}-{period:%Y%m}.xlsx"


class BlsCpiEffectsClient:
    async def for_period(self, period: date, table: int) -> dict[str, Decimal | None]:
        url = file_url(period, table)
        try:
            data, mime, final_url = await fetch_public_url_async(url, timeout=15, max_bytes=MAX_BYTES)
            if final_url != url or not mime or mime.split(";", 1)[0] != MIME:
                raise ValueError("fuente o tipo de archivo inesperado")
        except (httpx.HTTPError, ValueError) as exc:
            raise CpiEffectsError("tabla del BLS no disponible") from exc
        return parse_effects(data, period, table)


def parse_period(period: str) -> date:
    if not re.fullmatch(r"[0-9]{4}-(?:0[1-9]|1[0-2])", period):
        raise CpiEffectsError("mes publicado inválido")
    try:
        return date.fromisoformat(f"{period}-01")
    except ValueError as exc:
        raise CpiEffectsError("mes publicado inválido") from exc
