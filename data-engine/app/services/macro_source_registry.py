"""Registro único de fuentes macro oficiales que el Cerebro lee en vivo.

El Cerebro (y el pack de evidencia macro) solo conocen el CONTRATO de este
registro, nunca la fuente concreta: cada entrada declara cómo se pide la
fuente y bajo qué palabras la pregunta la invoca. Una fuente nueva (COT,
BEA, Census, SimFin, Treasury, SOFR, NFCI, World Bank, OCDE...) entra como
una fila más en ``MACRO_SOURCES`` cuando su servicio cumple el contrato;
no se cablea nada por fuente en el cerebro.

Contrato de cada servicio (fijado por eurostat_macro_service y
ecb_macro_service)::

    {"status": "ok" | "partial" | "unavailable",
     "indicators": [{"id", "nombre", "unidad", "fuente", "fuente_url",
                     "valor", "periodo", "estado", "aviso", ...}]}

``estado`` por indicador: ``ok``, ``desfasado``, ``sin_datos`` o
``no_disponible``; el ``aviso`` literal de la fuente SIEMPRE se propaga.
"""

from __future__ import annotations

import importlib
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

#: Estados que permiten mostrar la cifra; el resto se declara sin cifra.
ESTADOS_CON_CIFRA = ("ok", "desfasado")


@dataclass(frozen=True)
class MacroSourceSpec:
    """Una fuente macro oficial registrada."""

    id: str
    nombre: str
    # Ruta "modulo:funcion" del fetcher async que cumple el contrato.
    fetcher: str
    # Palabras (regex, ES+EN) que enrutan la pregunta a esta fuente.
    keywords: tuple[str, ...]
    # Regex propia compilada (derivada de keywords; no se pasa a mano).
    pattern: re.Pattern = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "pattern", re.compile(r"(?i)\b(?:" + "|".join(self.keywords) + r")"))


MACRO_SOURCES: tuple[MacroSourceSpec, ...] = (
    MacroSourceSpec(
        id="ecb",
        nombre="BCE",
        fetcher="app.services.ecb_macro_service:get_ecb_indicators",
        keywords=(
            r"bce",
            r"banco\s+central\s+europeo",
            r"ecb",
            r"eur[ií]bor",
            r"tipos?\s+de\s+inter[eé]s\s+(?:del\s+)?(?:bce|banco\s+central|euro)",
            r"tipo\s+(?:del\s+)?bce",
            r"bono\s+aaa",
            r"interest\s+rates?\s+(?:of\s+the\s+)?(?:ecb|euro)",
        ),
    ),
    MacroSourceSpec(
        id="eurostat",
        nombre="Eurostat",
        fetcher="app.services.eurostat_macro_service:get_eurostat_indicators",
        keywords=(
            r"eurostat",
            r"[aá]rea\s+euro",
            r"eurozona",
            r"zona\s+euro",
            r"euro\s+area",
            r"eurozone",
            r"paro\s+(?:del\s+|de\s+la\s+)?(?:[aá]rea|zona|euro)",
            r"pib\s+(?:del\s+|de\s+la\s+)?(?:[aá]rea|zona|euro)",
            r"unemployment\s+(?:in\s+the\s+)?euro",
            r"(?:gdp|pib)\s+euro(?:peo|zone|area|\s+area)",
        ),
    ),
)

#: Regex de "dame el panorama macro europeo": invoca TODAS las fuentes.
MACRO_GENERAL_RE = re.compile(
    r"(?i)\b(?:contexto\s+macro|panorama\s+macro|situaci[oó]n\s+macro|"
    r"macro\s+europea|econom[ií]a\s+(?:del\s+)?(?:[aá]rea|zona)?\s*euro|"
    r"european\s+macro|macro\s+(?:backdrop|context|outlook))\b"
)

# Lo macro europeo NO es la Fed ni el Tesoro USA: esas preguntas no enrutan
# aqui (las cubren las rutas guardadas / FRED del snapshot).
_MACRO_EXCLUDE_RE = re.compile(
    r"(?i)\b(?:fed|fomc|federal\s+reserve|treasury|tesoro\s+(?:de\s+)?(?:eeuu|usa)|"
    r"estados\s+unidos|eeuu|u\.?s\.?\s+(?:economy|rates?|treasury))\b"
)


def resolve_fetcher(spec: MacroSourceSpec) -> Callable[[], Awaitable[dict[str, Any]]]:
    """Importa perezosamente el fetcher declarado (facilita el monkeypatch en tests)."""
    module_name, func_name = spec.fetcher.split(":")
    module = importlib.import_module(module_name)
    return getattr(module, func_name)


def sources_for_question(question: str) -> list[MacroSourceSpec]:
    """Fuentes registradas que la pregunta invoca (vacia = no es macro europea)."""
    text = (question or "").strip()
    if not text or _MACRO_EXCLUDE_RE.search(text):
        return []
    if MACRO_GENERAL_RE.search(text):
        return list(MACRO_SOURCES)
    return [spec for spec in MACRO_SOURCES if spec.pattern.search(text)]


def period_label(indicator: dict[str, Any]) -> str | None:
    """Periodo legible: el texto de la fuente si lo trae, si no el crudo."""
    return indicator.get("periodo_texto") or indicator.get("periodo")


def indicator_line(indicator: dict[str, Any], *, english: bool) -> str:
    """Una cifra con su fuente, su periodo y su aviso: nunca una cifra desnuda.

    Sin valor (sin_datos / no_disponible) NO se muestra cifra: se declara el
    aviso literal de la fuente. Con valor pero desfasado, la cifra se muestra
    Y el aviso viaja en la misma linea (avisar en vez de ocultar).
    """
    nombre = indicator.get("nombre") or indicator.get("id") or "?"
    fuente = indicator.get("fuente") or "?"
    aviso = indicator.get("aviso")
    valor = indicator.get("valor")
    estado = indicator.get("estado")
    if valor is None or estado not in ESTADOS_CON_CIFRA:
        if english:
            return f"{nombre}: no figure ({fuente}). {aviso or ''}".strip()
        return f"{nombre}: sin cifra ({fuente}). {aviso or ''}".strip()
    periodo = period_label(indicator)
    unidad = indicator.get("unidad") or ""
    if english:
        line = f"{nombre}: {valor} {unidad}".strip()
        if periodo:
            line += f", period {periodo}"
        line += f" (source: {fuente})."
    else:
        line = f"{nombre}: {valor} {unidad}".strip()
        if periodo:
            line += f", periodo {periodo}"
        line += f" (fuente: {fuente})."
    if aviso:
        line += f" {aviso}"
    return line
