"""Cifras literales de la tesis: comprobar magnitud y periodo, no solo los dígitos.

Regla conservadora, no un verificador semántico de la frase. No convierte divisas,
escalas o puntos básicos, ni infiere unidades de una tabla o del título del documento.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping, Sequence
from decimal import Decimal
from typing import Any

_CLAUSE = re.compile(r"(?:[^;!?.\n]|\.(?=\d))+")
ISO_DATE = re.compile(r"\b(?:19|20)\d{2}-\d{2}-\d{2}\b")
_YEAR = re.compile(r"\b(?:FY\s*)?((?:19|20)\d{2})\b(?!-\d\d-\d\d)", re.I)
_QUARTER = re.compile(r"\b(?:Q([1-4])|([1-4])T)\b", re.I)
_NEGATED = re.compile(r"\b(?:not|no(?: fue| era)?(?: de| del)?|minus|menos)\s*$", re.I)
FIGURE = re.compile(
    r"(?<![\w.,$€£−+-])(?P<sign>[-−+]\s*)?"
    r"(?:(?P<prefix>US\$|[$€£]|USD|EUR|GBP)\s*(?P<post>[-−+]\s*)?)?"
    r"(?P<number>\d+(?:[.,]\d+)*)"
    r"(?:\s*(?P<scale>millions?\b|mill[oó]n(?:es)?\b|(?-i:M)\b|thousands?\b|mil\b|billions?\b))?"
    r"(?:\s*(?:de\s+)?(?P<unit>puntos\s+porcentuales\b|percentage\s+points?\b|pp\b|percent\b|por\s+ciento\b|%"
    r"|USD\b|GBP\b|EUR\b|euros?\b|pounds?\b|US\$|[$€£]|x\b|veces\b|times\b|bps\b|basis\s+points?\b|puntos\s+b[áa]sicos\b))?"
    r"(?!\w|[.,]\d)",
    re.I,
)
_UNITS = {
    "$": ("$", "us$", "usd"),
    "€": ("€", "eur", "euro", "euros"),
    "£": ("£", "gbp", "pound", "pounds"),
    "%": ("%", "percent", "por ciento"),
    "pp": ("pp", "puntos porcentuales", "percentage point", "percentage points"),
    "bps": ("bps", "basis point", "basis points", "puntos básicos", "puntos basicos"),
    "x": ("x", "veces", "times"),
}
_CANONICAL = {alias: key for key, aliases in _UNITS.items() for alias in aliases}
_Magnitude = tuple[Decimal, str, str]
_Period = tuple[str, str, str]


def _decimal(token: str) -> Decimal | None:
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+\.\d+", token):
        return Decimal(token.replace(",", ""))
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+,\d+", token):
        return Decimal(token.replace(".", "").replace(",", "."))
    if re.fullmatch(r"\d{1,3}[.,]\d{3}", token):
        return None  # 1.234: no adivinar si es decimal o separador de miles
    if re.fullmatch(r"\d+(?:[.,]\d+)?", token):
        return Decimal(token.replace(",", "."))
    return None


def _figures(text: str) -> Iterator[tuple[int, _Magnitude, _Period]]:
    for clause in _CLAUSE.finditer(text):
        sentence = clause.group()
        years = set(_YEAR.findall(sentence))
        quarters = {a or b for a, b in _QUARTER.findall(sentence)}
        dates = set(ISO_DATE.findall(sentence))
        if len(years) > 1 or len(quarters) > 1 or len(dates) > 1:
            continue  # una comparación de periodos no identifica qué cifra es de cuál
        period = (next(iter(years), ""), next(iter(quarters), ""), next(iter(dates), ""))
        for m in FIGURE.finditer(sentence):
            if (m["sign"] and m["post"]) or (m["prefix"] and m["unit"]):
                continue
            before = sentence[: m.start()].rstrip()
            after = sentence[m.end() :].lstrip()
            if _NEGATED.search(before) or (before.endswith("(") and after.startswith(")")):
                continue
            if re.search(r"\d\s+$", sentence[: m.start()]) or re.match(r"\s+\d", sentence[m.end() :]):
                continue  # no validar un fragmento de un importe con miles separados por espacios
            if m["prefix"] and re.match(r"(?:[mbk]|bn|mn|mm|trillions?)\b", after, re.I):
                continue
            unit = _CANONICAL.get(" ".join((m["prefix"] or m["unit"] or "").lower().split()), "")
            scale = (m["scale"] or "").lower()
            if not (unit or scale) or (scale and unit and unit not in "$€£"):
                continue
            if scale in ("mil", "thousand", "thousands"):
                scale = "k"
            elif scale:
                scale = "B" if scale.startswith("b") else "M"
            value = _decimal(m["number"])
            if value is None:
                continue
            if (m["sign"] or m["post"] or "").startswith(("-", "−")):
                value = value.copy_negate()
            yield clause.start() + m.start("number"), (value, unit, scale), period


class FigureSources:
    """Índice por redacción. Una cifra repetida en dos informes conserva ambas procedencias."""

    def __init__(self, passages: Sequence[Mapping[str, Any]]) -> None:
        self._index: dict[_Magnitude, list[tuple[int, _Period]]] = {}
        self.markers: dict[tuple[int, str], str] = {}
        for index, passage in enumerate(passages):
            for _, magnitude, period in _figures(str(passage.get("text") or "")):
                self._index.setdefault(magnitude, []).append((index, period))

    def matches(self, text: str) -> dict[int, int]:
        """Posición del primer dígito → primer pasaje compatible, sin usar la fecha de publicación como ejercicio."""
        matches: dict[int, int] = {}
        for offset, magnitude, (year, quarter, day) in _figures(text):
            for index, (year_src, quarter_src, day_src) in self._index.get(magnitude, []):
                if (year and year != year_src) or (day and day != day_src):
                    continue
                if (year or quarter) and quarter != quarter_src:
                    continue
                matches[offset] = index
                break
        return matches
