"""Herramienta de euríbor del Cerebro, con cita.

Responde «¿a cuánto está el euríbor?», «euríbor a 12 meses», «current
euribor»... con la MEDIA MENSUAL oficial pedida EN VIVO al BCE
(Data Portal SDW, CSV, sin clave, mismo conector que los tipos
oficiales): euríbor a 1, 3, 6 y 12 meses. El BCE solo publica la media
mensual de estas series: se declara como «media mensual de <mes>»,
nunca como dato del día, y cada cifra va con su mes y su fuente.

Composición DETERMINISTA (sin LLM). Si la fuente no responde,
fail-closed: ``None`` y la ruta normal sigue, con el aviso de fallo en
vivo (``LIVE_FAILURES``) cableado en ``chat_service.answer``.

NO es de esta herramienta: el euríbor de la hipoteca o el préstamo del
usuario (producto contratado), una previsión del euríbor (nunca se
inventa el futuro) ni los tipos oficiales del BCE (ruta de tipos).
"""

from __future__ import annotations

import asyncio
import logging
import re

from app.core.i18n import current_language_is_english as _english
from app.schemas import ChatResponse
from app.services.brain_live_tools import LIVE_FAILURES, _live_calls_allowed
from app.services.connectors.ecb_data import EcbDataClient, EcbObservation

logger = logging.getLogger(__name__)

_TIMEOUT_SECONDS = 10

#: Series FM del BCE: euríbor 1M, 3M, 6M y 12M, media mensual (no hay
#: diaria; la de 1 semana no existe en este flujo, verificado en vivo
#: 2026-12-10: HTTP 404).
_SERIES: tuple[tuple[str, str, str], ...] = tuple(
    (
        tenor,
        f"M.U2.EUR.RT.MM.EURIBOR{code}.HSTA",
        f"https://data.ecb.europa.eu/data/datasets/FM/FM.M.U2.EUR.RT.MM.EURIBOR{code}.HSTA",
    )
    for tenor, code in (
        ("1M", "1MD_"),
        ("3M", "3MD_"),
        ("6M", "6MD_"),
        ("12M", "1YD_"),
    )
)

#: Intención: la palabra «euríbor»/«euribor» es la pregunta entera.
_ASK_RE = re.compile(r"(?i)\beur[ií]bor\b")

#: Pregunta CONCEPTUAL pura («qué es X»): la responde el glosario, no un
#: volcado de datos en vivo. Lista exacta: en español «qué es/son» y
#: formas de definición son inequívocas; en inglés «what is the Fed
#: rate?» pide la CIFRA (pineado), así que solo «what does ... mean»,
#: «definition of» y «meaning of» son conceptuales.
_CONCEPT_RE = re.compile(
    r"(?i)\b(?:qu[eé]\s+(?:es|son|significa|quiere\s+decir)|"
    r"cu[aá]l\s+es\s+la\s+definici[oó]n\s+de|definici[oó]n\s+de|significado\s+de|"
    r"en\s+qu[eé]\s+consiste|a\s+qu[eé]\s+se\s+refiere|"
    r"what\s+does\s+[a-z][a-z\s-]*?\s+mean|definition\s+of|meaning\s+of)\b"
)

#: Lo que NO es la media oficial: producto contratado del usuario
#: (su hipoteca, su préstamo) o una previsión (nunca se inventa).
_EXCLUDE_RE = re.compile(
    r"(?i)\b(?:mi\s+hipoteca|my\s+mortgage|mi\s+pr[eé]stamo|my\s+loan|"
    r"previsi[oó]n|forecast|estar[aá]\b|will\s+be|subir[aá]|bajar[aá])\b"
)

#: Plazo pedido explícitamente; sin plazo se responden los cuatro.
_TENOR_RES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)\b(?:1\s*mes\b|un\s+mes|1\s*month|one\s+month|1m)\b"), "1M"),
    (re.compile(r"(?i)\b(?:3\s*meses|tres\s+meses|3\s*months?|3m)\b"), "3M"),
    (re.compile(r"(?i)\b(?:6\s*meses|seis\s+meses|6\s*months?|6m)\b"), "6M"),
    (
        re.compile(r"(?i)\b(?:12\s*meses|doce\s+meses|12\s*months?|1\s*año|un\s+año|1\s*year|12m|1y)\b"),
        "12M",
    ),
)

_LABEL_ES = {"1M": "1 mes", "3M": "3 meses", "6M": "6 meses", "12M": "12 meses"}
_LABEL_EN = {"1M": "1-month", "3M": "3-month", "6M": "6-month", "12M": "12-month"}
_PAGE = {tenor: url for tenor, _, url in _SERIES}

_MESES_ES = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)
_MESES_EN = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)


def _fmt(value: float, english: bool) -> str:
    """Tipo con dos decimales; en español el decimal va con coma («2,79%»)."""
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return text if english else text.replace(".", ",")


def _mes(period: str, english: bool) -> str:
    """«2026-11» -> «noviembre de 2026» / «November 2026»."""
    year, month = period.split("-", 1)
    names = _MESES_EN if english else _MESES_ES
    name = names[int(month) - 1]
    return f"{name} {year}" if english else f"{name} de {year}"


async def _fetch_euribor() -> list[tuple[str, str, float]] | None:
    """[(plazo, periodo, valor)] del BCE, o None si la fuente no responde."""
    try:
        client = EcbDataClient()

        async def _all() -> list[list[EcbObservation]]:
            return await asyncio.gather(*(client.last("FM", key, n=1) for _, key, _ in _SERIES))

        results = await asyncio.wait_for(_all(), timeout=_TIMEOUT_SECONDS)
    except Exception:  # noqa: BLE001 - una fuente caída no rompe el chat
        logger.warning("euribor tool: BCE no responde", exc_info=True)
        return None
    if not all(results):
        # Una serie sin datos es la fuente incompleta: ninguna cifra sin
        # la otra declarada, fail-closed.
        return None
    return [
        (tenor, result[-1].period, result[-1].value)
        for (tenor, _, _), result in zip(_SERIES, results, strict=True)
    ]


async def answer_euribor_question(question: str) -> ChatResponse | None:
    """Respuesta determinista del euríbor, o None si no es la pregunta."""
    text = (question or "").strip()
    if not text or not _ASK_RE.search(text) or _EXCLUDE_RE.search(text) or _CONCEPT_RE.search(text):
        return None
    if not _live_calls_allowed():
        return None
    english = _english()

    wanted = [tenor for pattern, tenor in _TENOR_RES if pattern.search(text)]
    if not wanted:
        wanted = [tenor for _, tenor in _TENOR_RES]

    data = await _fetch_euribor()
    if data is None:
        sink = LIVE_FAILURES.get()
        if sink is not None:
            sink.append("the official Euribor" if english else "el euríbor oficial")
        return None

    by_tenor = {tenor: (period, value) for tenor, period, value in data}
    parts = []
    citations = []
    for tenor in wanted:
        period, value = by_tenor[tenor]
        mes = _mes(period, english)
        if english:
            parts.append(f"{_LABEL_EN[tenor]} Euribor {_fmt(value, english)}% (monthly average for {mes})")
        else:
            parts.append(f"euríbor a {_LABEL_ES[tenor]} {_fmt(value, english)}% (media mensual de {mes})")
        citations.append(
            {
                "type": "macro",
                "id": f"ecb:euribor-{tenor.lower()}",
                "title": "ECB Data Portal, Euribor (monthly average)",
                "url": _PAGE[tenor],
            }
        )
    if english:
        answer = "**Euribor**: " + "; ".join(parts) + "."
    else:
        answer = "**Euríbor**: " + "; ".join(parts) + "."
    return ChatResponse(
        answer=answer,
        sources=citations,
        model="deterministic",
        prompt_version="brain-euribor-v1",
        confidence=0,
        llm_trace={"path": "euribor_live", "provider_calls": 0, "generated": False},
    )
