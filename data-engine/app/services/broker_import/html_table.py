"""Lectura segura de exports de broker que son tablas HTML con extension .xls.

MyInvestor/Inversis entrega «Operaciones.xls» y «Movimientos.xls» que por
dentro son HTML (ISO-8859-1 declarado), no libros Excel. Se lee con el
``html.parser`` de la libreria estandar: sin red, sin ejecutar scripts, sin
resolver entidades externas. Se expanden los ``colspan``; el valor numerico
usa el atributo ``x:num`` de Excel cuando existe (sin separadores de miles).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser

from app.services.transaction_import_service import MAX_IMPORT_BYTES, MAX_IMPORT_ROWS


@dataclass(frozen=True)
class Cell:
    text: str
    num: str | None = None

    @property
    def value(self) -> str:
        return self.num if self.num else self.text


def looks_like_html(file_bytes: bytes) -> bool:
    """Empieza por una etiqueta HTML (no basta con que «<table» salga dentro de un CSV)."""
    head = file_bytes[:4096].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    return head.startswith((b"<html", b"<table", b"<!doctype html"))


def decode_html(file_bytes: bytes) -> str:
    """UTF-8 estricto (lo que llega por la API) y, si no, ISO-8859-1 (el fichero original)."""
    try:
        return file_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        return file_bytes.decode("latin-1")


class _TableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[Cell]] = []
        self._row: list[Cell] | None = None
        self._cell: list[str] | None = None
        self._attrs: dict[str, str | None] = {}
        self._depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "table":
            self._depth += 1
        elif tag == "tr" and self._depth == 1:
            self._row = []
        elif tag in ("td", "th") and self._row is not None and self._depth == 1:
            self._cell = []
            self._attrs = dict(attrs)
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag == "table":
            self._depth = max(0, self._depth - 1)
        elif tag in ("td", "th") and self._row is not None and self._cell is not None and self._depth == 1:
            text = re.sub(r"\s+", " ", "".join(self._cell).replace("\xa0", " ")).strip()
            num = (self._attrs.get("x:num") or "").strip() or None
            span_raw = self._attrs.get("colspan") or "1"
            span = int(span_raw) if span_raw.isdigit() else 1
            self._row.extend([Cell(text, num)] * max(1, min(span, 50)))
            self._cell = None
        elif tag == "tr" and self._row is not None and self._depth == 1:
            if any(c.text for c in self._row):
                self.rows.append(self._row)
            self._row = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def parse_html_rows(file_bytes: bytes) -> list[list[Cell]]:
    if len(file_bytes) > MAX_IMPORT_BYTES:
        raise ValueError("El archivo supera el tamano maximo de importacion")
    parser = _TableParser()
    parser.feed(decode_html(file_bytes))
    parser.close()
    if len(parser.rows) > MAX_IMPORT_ROWS:
        raise ValueError(f"El archivo supera el maximo de {MAX_IMPORT_ROWS} filas; dividelo en varios lotes")
    return parser.rows
