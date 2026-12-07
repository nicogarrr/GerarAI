"""Item 1 (negocio) y ejecutivos del ultimo 10-K, en texto LITERAL con procedencia.

Fuente gratis: ``data.sec.gov/submissions`` -> documento principal del 10-K en
``www.sec.gov/Archives``. Sin LLM y sin derivados: solo se devuelve lo que el
emisor escribio, o un hueco declarado en ``gaps`` cuando el patron no lo
localiza o no pasa la validacion. Nunca se completa un hueco con otra fuente.

- ``business``: la seccion "Item 1. Business" (reutiliza ``business_affinity``),
  recortada a ``MAX_SECTION_CHARS`` con ``business_truncated`` explicito.
- ``executives``: filas nombre / edad / cargo de la tabla "Information about our
  Executive Officers" cuando existe en el 10-K. Una fila solo cuenta si el
  nombre es un nombre propio, la edad esta en 28-90 y el cargo contiene una
  palabra de cargo directivo; con menos de ``MIN_EXECUTIVES`` filas validas el
  resultado es un hueco, no una lista parcial. Muchos emisores remiten esa
  informacion al DEF 14A: entonces ``executives`` queda vacio y ``gaps`` lo dice.

Solo lectura: no escribe en la base de datos. Toda peticion pasa por el pacer
compartido de la SEC.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from app.services.business_affinity import (
    MAX_SECTION_CHARS,
    business_section,
    latest_annual_url,
    plain_text,
)
from app.services.class_filer_eps_service import _fetch_bytes
from app.services.connectors import sec_pacing

MIN_EXECUTIVES = 3
MIN_AGE, MAX_AGE = 28, 90
EXEC_WINDOW_CHARS = 6000

_HEADING = re.compile(
    r"^[ \t]*(?:information\s+about\s+(?:our\s+|the\s+)?executive\s+officers"
    r"|executive\s+officers\s+of\s+(?:the\s+)?(?:registrant|company)"
    r"|our\s+executive\s+officers)\b[^\n]{0,60}$",
    re.I | re.M,
)
_NEXT_ITEM = re.compile(r"^[ \t]*item\s+\d", re.I | re.M)
_ROW = re.compile(
    r"^([A-Z][A-Za-z.'\u2019\-]+(?: [A-Z][A-Za-z.'\u2019\-]+){1,4}),?\s+(\d{2})\s+(\S.{3,200})$", re.M
)
_ROLE = re.compile(
    r"\b(chief|president|officer|vice|director|counsel|treasurer|secretary|controller|"
    r"chairman|chair|head|executive|general manager|principal)\b",
    re.I,
)
_ACCESSION = re.compile(r"/(\d{18})/")


@dataclass(frozen=True)
class Executive:
    name: str
    age: int
    title: str


@dataclass(frozen=True)
class AnnualReportText:
    cik: int
    source_url: str | None
    accession: str | None
    form: str | None
    filed: str | None
    business: str | None
    business_truncated: bool
    executives: tuple[Executive, ...]
    gaps: tuple[str, ...]


def extract_executives(text: str) -> tuple[Executive, ...]:
    """Filas validas de la mejor tabla de ejecutivos del texto, o () si no hay >= MIN_EXECUTIVES."""
    best: list[Executive] = []
    for heading in _HEADING.finditer(text):
        window = text[heading.end() : heading.end() + EXEC_WINDOW_CHARS]
        stop = _NEXT_ITEM.search(window)
        if stop:
            window = window[: stop.start()]
        rows: list[Executive] = []
        for name, age, title in _ROW.findall(window):
            if MIN_AGE <= int(age) <= MAX_AGE and _ROLE.search(title):
                executive = Executive(name, int(age), title.strip())
                if executive not in rows:
                    rows.append(executive)
        if len(rows) > len(best):
            best = rows
    return tuple(best) if len(best) >= MIN_EXECUTIVES else ()


def _paced_get_text(url: str) -> str:
    sec_pacing.pacer.wait_sync()
    return _fetch_bytes(url).decode("utf-8", "ignore")


def extract_annual_report_text(
    cik: int, get_text: Callable[[str], str] = _paced_get_text
) -> AnnualReportText:
    """Item 1 y ejecutivos del ultimo 10-K. Dos peticiones a la SEC."""
    found = latest_annual_url(cik, get_text)
    if found is None:
        return AnnualReportText(cik, None, None, None, None, None, False, (), ("sin_10k_bajo_este_cik",))
    url, form, filed = found
    accession_match = _ACCESSION.search(url)
    accession = None
    if accession_match:
        raw = accession_match.group(1)
        accession = f"{raw[:10]}-{raw[10:12]}-{raw[12:]}"
    text = plain_text(get_text(url))
    gaps: list[str] = []
    business = business_section(text)
    if business is None:
        gaps.append("item1_no_localizado")
    executives = extract_executives(text)
    if not executives:
        gaps.append("ejecutivos_no_localizados_en_el_10k")
    return AnnualReportText(
        cik,
        url,
        accession,
        form,
        filed,
        business,
        business is not None and len(business) >= MAX_SECTION_CHARS,
        executives,
        tuple(gaps),
    )
