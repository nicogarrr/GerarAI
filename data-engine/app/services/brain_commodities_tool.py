"""Herramienta de materias primas del Cerebro, con cita.

Responde «¿a cuánto está el oro?», «¿a cómo está el petróleo?», «gold
price», «¿a cuánto está el barril?»... con el futuro de referencia
(vencimiento más cercano) pedido EN VIVO a Yahoo Finance (conector yahoo,
sin clave): oro, plata y cobre (COMEX); petróleo WTI, Brent y gas natural
(NYMEX).

Composición DETERMINISTA (sin LLM): cada precio con su fecha y hora
(regularMarketTime de la fuente); nunca una cifra sin fecha. Un precio de
hace más de _STALE_HOURS horas se presenta como «último precio
registrado», nunca como si fuera de ahora; sin timestamp no hay precio.
Si una materia prima no responde, se responde con las demás y se declara
la que falta (avisar en vez de ocultar); si ninguna responde, fail-closed:
``None`` y la ruta normal sigue, con el aviso en vivo (``LIVE_FAILURES``)
cableado en ``chat_service.answer``.

«Petróleo» a secas (o «el barril») da WTI y Brent; «las materias primas»
da las seis. NO es de esta herramienta: comprar o vender (ruta de
consejo), la cartera del usuario, ni divisas (ruta FX).
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime

from app.core.i18n import current_language_is_english as _english
from app.core.local_date import USER_TIMEZONE
from app.schemas import ChatResponse
from app.services.brain_earnings_tool import _fecha
from app.services.brain_live_tools import LIVE_FAILURES, _live_calls_allowed

logger = logging.getLogger(__name__)


def _es_number(text: str) -> str:
    """«3,784.50» -> «3.784,50»: separadores de miles y decimales al español."""
    return text.replace(",", "\0").replace(".", ",").replace("\0", ".")


_TIMEOUT_SECONDS = 8.0

#: Por encima de esta edad el precio se presenta como «último registrado»
#: (con su fecha), nunca como precio de ahora.
_STALE_HOURS = 8.0

_YAHOO_URL = "https://finance.yahoo.com/quote/"

#: Códigos de mercado de Yahoo → nombre del mercado.
_EXCHANGES = {"CMX": "COMEX", "NYM": "NYMEX"}

#: Materias primas cubiertas: clave → (símbolo Yahoo, nombre ES, nombre EN,
#: unidad ES, unidad EN).
_COMMODITIES: dict[str, tuple[str, str, str, str, str]] = {
    "GOLD": ("GC=F", "Oro", "Gold", "USD por onza troy", "USD per troy ounce"),
    "SILVER": ("SI=F", "Plata", "Silver", "USD por onza troy", "USD per troy ounce"),
    "WTI": ("CL=F", "Petróleo WTI", "WTI crude", "USD por barril", "USD per barrel"),
    "BRENT": ("BZ=F", "Petróleo Brent", "Brent crude", "USD por barril", "USD per barrel"),
    "NATGAS": ("NG=F", "Gas natural", "Natural gas", "USD por MMBtu", "USD per MMBtu"),
    "COPPER": ("HG=F", "Cobre", "Copper", "USD por libra", "USD per pound"),
}

#: Patrones que nombran cada materia prima (sin ambigüedad de sentido
#: común: «oro»/«plata»/«cobre» son metales en contexto de precio).
_NAMED: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...] = (
    (re.compile(r"(?i)\b(?:oro|gold)\b"), ("GOLD",)),
    (re.compile(r"(?i)\b(?:plata|silver)\b"), ("SILVER",)),
    (re.compile(r"(?i)\bwti\b"), ("WTI",)),
    (re.compile(r"(?i)\bbrent\b"), ("BRENT",)),
    (
        re.compile(r"(?i)\b(?:petr[oó]leo|crudo|oil|barril(?:es)?)\b"),
        ("WTI", "BRENT"),
    ),
    (re.compile(r"(?i)\b(?:gas\s+natural|natural\s+gas)\b"), ("NATGAS",)),
    (re.compile(r"(?i)\b(?:cobre|copper)\b"), ("COPPER",)),
)

#: Pregunta genérica por todas («las materias primas», «commodities»).
_ALL_RE = re.compile(r"(?i)\b(?:materias?\s+primas?|commodit\w+)\b")

_ASK_RE = re.compile(
    r"(?i)\b(?:a\s+(?:cu[aá]nto|c[oó]mo)|precio|cotiza\w*|cu[aá]nto\s+(?:est[aá]|vale)|"
    r"price|quote|how\s+much|worth)\b"
)

#: No es de esta herramienta: compraventa ni la cartera del usuario.
_EXCLUDE_RE = re.compile(
    r"(?i)\b(?:cartera|portafolio|posici\w*|portfolio|holdings?|"
    r"vend\w*|compr\w*|buy|sell)\b"
)


async def _quote(symbol: str) -> dict:
    """Meta de cotización de Yahoo para un símbolo (puntos de sutura en tests)."""
    from app.services.connectors.yahoo import YahooFinanceClient

    return await asyncio.wait_for(YahooFinanceClient().quote(symbol), timeout=_TIMEOUT_SECONDS)


def _commodities_in(text: str) -> list[str]:
    """Claves pedidas, sin duplicar; vacío si no se nombra ninguna."""
    keys: list[str] = []
    for pattern, group in _NAMED:
        if pattern.search(text):
            for key in group:
                if key not in keys:
                    keys.append(key)
    return keys


def answer_lines(
    quotes: dict[str, dict | None],
    *,
    now: datetime,
    english: bool,
) -> tuple[list[str], list[dict], list[str]]:
    """Líneas, citas y nombres de materias primas caídas."""
    lines: list[str] = []
    citations: list[dict] = []
    missing: list[str] = []
    for key, quote in quotes.items():
        symbol, name_es, name_en, unit_es, unit_en = _COMMODITIES[key]
        name = name_en if english else name_es
        if quote is None:
            missing.append(name_en if english else name_es.lower())
            continue
        price = quote.get("regularMarketPrice")
        ts = quote.get("regularMarketTime")
        if price is None or ts is None:
            missing.append(name_en if english else name_es.lower())
            continue
        stamp = datetime.fromtimestamp(int(ts), USER_TIMEZONE)
        age_hours = (now - stamp).total_seconds() / 3600.0
        exchange = _EXCHANGES.get(str(quote.get("exchangeName") or ""), str(quote.get("exchangeName") or ""))
        currency = str(quote.get("currency") or "USD")
        unit = (unit_en if english else unit_es).replace("USD", currency)
        price_txt = format(float(price), ",.2f")
        if not english:
            price_txt = _es_number(price_txt)
        fecha = _fecha(stamp.date(), english)
        hora = stamp.strftime("%H:%M")
        if english:
            when = (
                f"last price recorded on {fecha} at {hora}"
                if age_hours > _STALE_HOURS
                else f"as of {fecha}, {hora}"
            )
            lines.append(f"**{name}** ({exchange} front-month future): {price_txt} {unit}, {when}.")
        else:
            when = (
                f"último precio registrado el {fecha} a las {hora}"
                if age_hours > _STALE_HOURS
                else f"a las {hora} del {fecha}"
            )
            lines.append(
                f"**{name}** (futuro {exchange}, vencimiento más cercano): {price_txt} {unit}, {when}."
            )
        citations.append(
            {
                "type": "commodity_quote",
                "id": f"yahoo:{symbol}",
                "title": f"Yahoo Finance, {symbol} ({exchange})",
                "url": f"{_YAHOO_URL}{symbol}",
            }
        )
    return lines, citations, missing


async def answer_commodities_question(question: str, *, now: datetime | None = None) -> ChatResponse | None:
    """Precios de materias primas con fuente y fecha, o None si no procede.

    ``None`` significa «esta herramienta no se hace cargo»: la pregunta no
    es de precio de materias primas, es de compraventa/cuenta, o ninguna
    fuente respondió; la ruta normal responde después.
    """
    text = (question or "").strip()
    if not text or _EXCLUDE_RE.search(text):
        return None
    keys = _commodities_in(text)
    if not keys and _ALL_RE.search(text):
        keys = list(_COMMODITIES)
    if not keys or not _ASK_RE.search(text):
        return None
    if not _live_calls_allowed():
        return None
    english = _english()
    now = now or datetime.now(USER_TIMEZONE)

    async def _one(key: str) -> tuple[str, dict | None]:
        symbol = _COMMODITIES[key][0]
        try:
            return key, await _quote(symbol)
        except Exception:  # noqa: BLE001 - una materia caída no rompe las demás
            logger.warning("commodity quote failed: %s", symbol, exc_info=True)
            return key, None

    quotes = dict(await asyncio.gather(*(_one(key) for key in keys)))
    lines, citations, missing = answer_lines(quotes, now=now, english=english)
    if not lines:
        sink = LIVE_FAILURES.get()
        if sink is not None:
            sink.append("commodity prices" if english else "los precios de las materias primas")
        return None
    if missing:
        if english:
            lines.append(
                f"Heads-up: {' and '.join(missing)} did not answer just now; only live data is shown."
            )
        else:
            lines.append(
                f"Ojo: {' y '.join(missing)} no responde ahora mismo; solo se muestra lo pedido en vivo."
            )
    return ChatResponse(
        answer="\n".join(lines),
        sources=citations,
        model="deterministic",
        prompt_version="brain-commodities-v1",
        confidence=0.9,
        llm_trace={"path": "commodities_live", "provider_calls": 0, "generated": False},
    )
