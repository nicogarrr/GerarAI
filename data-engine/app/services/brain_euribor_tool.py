"""Herramienta de euríbor del Cerebro, con cita.

Responde «¿a cuánto está el euríbor?», «euríbor a 12 meses», «current
euribor»... con la MEDIA MENSUAL oficial pedida EN VIVO al BCE
(Data Portal SDW, CSV, sin clave, mismo conector que los tipos
oficiales): euríbor a 3 meses y a 12 meses. El BCE solo publica la media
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
from app.services.connectors.ecb_data import EcbDataClient

logger = logging.getLogger(__name__)

_TIMEOUT_SECONDS = 10

#: Series FM del BCE: euríbor 3M y 12M, media mensual (no hay diaria).
_KEY_3M = "M.U2.EUR.RT.MM.EURIBOR3MD_.HSTA"
_KEY_12M = "M.U2.EUR.RT.MM.EURIBOR1YD_.HSTA"
_ECB_PAGE_3M = "https://data.ecb.europa.eu/data/datasets/FM/FM.M.U2.EUR.RT.MM.EURIBOR3MD_.HSTA"
_ECB_PAGE_12M = "https://data.ecb.europa.eu/data/datasets/FM/FM.M.U2.EUR.RT.MM.EURIBOR1YD_.HSTA"

#: Intención: la palabra «euríbor»/«euribor» es la pregunta entera.
_ASK_RE = re.compile(r"(?i)\beur[ií]bor\b")

#: Lo que NO es la media oficial: producto contratado del usuario
#: (su hipoteca, su préstamo) o una previsión (nunca se inventa).
_EXCLUDE_RE = re.compile(
    r"(?i)\b(?:mi\s+hipoteca|my\s+mortgage|mi\s+pr[eé]stamo|my\s+loan|"
    r"previsi[oó]n|forecast|estar[aá]\b|will\s+be|subir[aá]|bajar[aá])\b"
)

#: Plazo pedido explícitamente; sin plazo se responden los dos.
_TENOR_3M_RE = re.compile(r"(?i)\b(?:3\s*meses|tres\s+meses|3\s*months?|3m)\b")
_TENOR_12M_RE = re.compile(
    r"(?i)\b(?:12\s*meses|doce\s+meses|12\s*months?|1\s*año|un\s+año|1\s*year|12m|1y)\b"
)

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

        async def _both() -> tuple:
            return (
                await client.last("FM", _KEY_3M, n=1),
                await client.last("FM", _KEY_12M, n=1),
            )

        three, twelve = await asyncio.wait_for(_both(), timeout=_TIMEOUT_SECONDS)
    except Exception:  # noqa: BLE001 - una fuente caída no rompe el chat
        logger.warning("euribor tool: BCE no responde", exc_info=True)
        return None
    if not three or not twelve:
        return None
    return [
        ("3M", three[-1].period, three[-1].value),
        ("12M", twelve[-1].period, twelve[-1].value),
    ]


async def answer_euribor_question(question: str) -> ChatResponse | None:
    """Respuesta determinista del euríbor, o None si no es la pregunta."""
    text = (question or "").strip()
    if not text or not _ASK_RE.search(text) or _EXCLUDE_RE.search(text):
        return None
    if not _live_calls_allowed():
        return None
    english = _english()

    tenors = []
    if _TENOR_3M_RE.search(text):
        tenors.append("3M")
    if _TENOR_12M_RE.search(text):
        tenors.append("12M")
    wanted = tenors or ["3M", "12M"]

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
            label = "3-month" if tenor == "3M" else "12-month"
            parts.append(f"{label} Euribor {_fmt(value, english)}% (monthly average for {mes})")
        else:
            label = "3 meses" if tenor == "3M" else "12 meses"
            parts.append(f"euríbor a {label} {_fmt(value, english)}% (media mensual de {mes})")
        citations.append(
            {
                "type": "macro",
                "id": f"ecb:euribor-{tenor.lower()}",
                "title": "ECB Data Portal, Euribor (monthly average)",
                "url": _ECB_PAGE_3M if tenor == "3M" else _ECB_PAGE_12M,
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
        confidence=0.9,
        llm_trace={"path": "euribor_live", "provider_calls": 0, "generated": False},
    )
