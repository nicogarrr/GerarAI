"""Herramienta de índices del Cerebro: niveles de los grandes índices en vivo.

Responde preguntas sobre índices («¿cómo va el IBEX?», «¿a cómo está el
S&P 500?», «¿cómo van los índices?», «how is the Nasdaq doing?») pidiendo
el nivel al proveedor de cotizaciones EN EL MOMENTO de la pregunta: los
índices no son empresas del catálogo, así que la ruta de cotización en
vivo de empresas no los cubre y estas preguntas caían al LLM sin dato.

Composición DETERMINISTA (sin LLM): nivel con variación de la sesión, marca
temporal, estado de la sesión y fuente citados; nunca una cifra sin fecha.
Fail-closed: si el proveedor no responde para ningún índice pedido,
devuelve ``None`` y la pregunta sigue a la ruta guardada (con el aviso de
fallo en vivo ya cableado en ``chat_service.answer``).

Las preguntas de régimen de mercado («¿cómo está el mercado?», «¿hay
riesgo?») NO son de esta herramienta: las responde la ruta de régimen con
el snapshot guardado. Cripto tampoco: tiene su propia ruta.
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import UTC, datetime

from app.core.i18n import current_language_is_english as _english
from app.schemas import ChatResponse
from app.services.brain_live_tools import (
    _SESSION_LABELS,
    LIVE_FAILURES,
    _instante,
    _live_calls_allowed,
    _pct,
)
from app.services.extended_quote_service import ExtendedQuote, extended_quote_service

logger = logging.getLogger(__name__)

_INDEX_TIMEOUT_SECONDS = 6.0


class _Index:
    def __init__(self, pattern: str, symbol: str, name_es: str, name_en: str) -> None:
        self.re = re.compile(pattern)
        self.symbol = symbol
        self.name_es = name_es
        self.name_en = name_en


#: Catálogo de índices reconocidos: patrón sobre la pregunta, símbolo del
#: proveedor y nombre para mostrar. Los cuatro primeros son también el
#: conjunto por defecto de «¿cómo van los índices?».
_INDICES: tuple[_Index, ...] = (
    _Index(r"(?i)\bibex\b", "^IBEX", "IBEX 35", "IBEX 35"),
    _Index(r"(?i)\beuro\s?stoxx\b|\bstoxx\s?50\b", "^STOXX50E", "EuroStoxx 50", "EuroStoxx 50"),
    _Index(r"(?i)\bs\s?&\s?p\s?500\b|\bs&p\b|\bspx\b|\bsp500\b", "^GSPC", "S&P 500", "S&P 500"),
    _Index(r"(?i)\bnasdaq\b", "^IXIC", "Nasdaq Composite", "Nasdaq Composite"),
    _Index(r"(?i)\bdow\s*jones\b|\bdow\b", "^DJI", "Dow Jones", "Dow Jones"),
    _Index(r"(?i)\bdax\b", "^GDAXI", "DAX", "DAX"),
    _Index(r"(?i)\bcac\s?40\b|\bcac\b", "^FCHI", "CAC 40", "CAC 40"),
    _Index(r"(?i)\bftse\b", "^FTSE", "FTSE 100", "FTSE 100"),
    _Index(r"(?i)\bnikkei\b", "^N225", "Nikkei 225", "Nikkei 225"),
)

_DEFAULT_SET: tuple[str, ...] = ("^IBEX", "^STOXX50E", "^GSPC", "^IXIC")

#: Pregunta genérica por «los índices» (sin nombrar uno concreto).
_GENERIC_RE = re.compile(r"(?i)\b(?:[ií]ndices|indices|markets?\s+today|los\s+mercados)\b")

#: Intención de nivel/cotización sobre un índice.
_ASK_RE = re.compile(
    r"(?i)\b(?:c[oó]mo\s+(?:va|van|est[aá]n?|anda[ns]?)|a\s+c[oó]mo\s+est[aá]n?|"
    r"cotiza\w*|nivel|puntos|sube|baja|cae|"
    r"how\s+(?:is|are|does)|doing|level|up|down|performance)\b"
)

#: Lo que NO es nivel de índice: régimen/riesgo (ruta de régimen guardada),
#: cripto (su ruta propia), empresas concretas con comparación o análisis
#: (ruta de cotización de empresa / datos guardados).
_EXCLUDE_RE = re.compile(
    r"(?i)\b(?:r[eé]gimen|regime|riesgo|risk|miedo|fear|vix|volatilidad|"
    r"bitcoin|btc|ethereum|eth\b|cripto|crypto|"
    r"cartera|portfolio|posici[oó]n|compra|vende|tesis|dividendo|"
    # Comparativas y causales: el nivel suelto no responde «frente a» ni
    # «por qué»; esas preguntas van a la ruta de empresa/guardada o al LLM.
    r"vs\b|versus|compar|correlaci[oó]n|frente|against|contra|por\s+qu[eé]|why)\b"
)


def _indices_in(text: str) -> list[_Index]:
    """Índices nombrados en la pregunta, o el conjunto por defecto."""
    named = [index for index in _INDICES if index.re.search(text)]
    if named:
        return named
    if _GENERIC_RE.search(text):
        by_symbol = {index.symbol: index for index in _INDICES}
        return [by_symbol[symbol] for symbol in _DEFAULT_SET]
    return []


def _points(value: float, english: bool) -> str:
    rendered = f"{value:,.2f}"
    if english:
        return rendered
    return rendered.replace(",", " ").replace(".", ",")


def _index_line(index: _Index, quote: ExtendedQuote, english: bool) -> str:
    """Nivel con variación, marca temporal, sesión y fuente: nunca sin fecha."""
    name = index.name_en if english else index.name_es
    assert quote.price is not None and quote.timestamp is not None  # filtrado antes
    instant = _instante(quote.timestamp, english)
    session_es, session_en = _SESSION_LABELS.get(quote.session, _SESSION_LABELS["cerrado"])
    session = session_en if english else session_es
    change = ""
    if quote.change_percent is not None:
        pct = _pct(quote.change_percent, english)
        change = f"{pct} % {'in the session, ' if english else 'en la sesión, '}"
    unit = "points" if english else "puntos"
    # Igual que la ruta hermana de empresas: un nivel con retraso se declara,
    # nunca se pinta como dato en directo.
    delayed = (
        " Delayed quote."
        if quote.status == "retrasado" and english
        else (" Cotización con retraso." if quote.status == "retrasado" else "")
    )
    if english:
        return f"**{name}**: {_points(quote.price, english)} {unit} ({change}at {instant}, {session}; {quote.source}).{delayed}"
    return f"**{name}**: {_points(quote.price, english)} {unit} ({change}a las {instant}, {session}; {quote.source}).{delayed}"


async def answer_index_question(question: str) -> ChatResponse | None:
    """Niveles de índices pedidos ahora, o None si no procede.

    ``None`` significa «esta herramienta no se hace cargo»: la pregunta no
    es de índices, es de régimen/cripto/empresa, o el proveedor no dio
    ningún nivel; la ruta normal responde después.
    """
    text = (question or "").strip()
    if not text or not _live_calls_allowed() or _EXCLUDE_RE.search(text):
        return None
    indices = _indices_in(text)
    if not indices or not _ASK_RE.search(text):
        return None
    english = _english()

    async def fetch(symbol: str) -> ExtendedQuote:
        try:
            return await asyncio.wait_for(extended_quote_service.get(symbol), timeout=_INDEX_TIMEOUT_SECONDS)
        except Exception:  # noqa: BLE001 - un índice caído no rompe el resto
            return ExtendedQuote(ticker=symbol, fetched_at=int(datetime.now(UTC).timestamp()))

    quotes = await asyncio.gather(*(fetch(index.symbol) for index in indices))
    live = [
        (index, quote)
        for index, quote in zip(indices, quotes, strict=True)
        if quote.price is not None and quote.timestamp is not None and quote.status != "unavailable"
    ]
    if not live:
        sink = LIVE_FAILURES.get()
        if sink is not None:
            sink.append("the index quotes" if english else "las cotizaciones de índices")
        return None
    failed = [
        index
        for index, quote in zip(indices, quotes, strict=True)
        if quote.price is None or quote.timestamp is None or quote.status == "unavailable"
    ]
    lines = [_index_line(index, quote, english) for index, quote in live]
    for index in failed:
        name = index.name_en if english else index.name_es
        if english:
            lines.append(f"**{name}**: no live level right now (the provider did not answer).")
        else:
            lines.append(f"**{name}**: sin nivel en directo ahora (el proveedor no ha respondido).")
    sources = [
        {
            "type": "live_quote",
            "id": quote.timestamp or 0,
            "title": f"Quote {index.name_en} · Yahoo Finance"
            if english
            else f"Cotización {index.name_es} · Yahoo Finance",
            "url": f"https://finance.yahoo.com/quote/%5E{index.symbol[1:]}",
        }
        for index, quote in live
    ]
    return ChatResponse(
        answer="\n".join(lines),
        sources=sources,
        model="deterministic",
        prompt_version="brain-index-v1",
        confidence=0.9,
        llm_trace={"path": "index_live", "provider_calls": 0, "generated": False},
    )
