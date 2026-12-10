"""Herramienta del calendario de dividendos del Cerebro, con cita.

Responde «¿qué dividendos hay hoy?», «¿qué empresas pagan dividendo esta
semana?»... con el calendario público de dividendos de NASDAQ pedido EN
VIVO (conector ``earnings_calendar.fetch_dividends_range``, sin clave),
día a día. Composición DETERMINISTA (sin LLM): cada día con su fecha, cada
dividendo con su importe y su fecha de pago; nunca una cifra sin fecha.

Degradación honesta (avisar en vez de ocultar): si NASDAQ no responde
ningún día, fail-closed (``None`` y la ruta normal sigue, con el aviso de
fallo en vivo ``LIVE_FAILURES`` cableado en ``chat_service.answer``); si
solo fallan algunos días, se responde con los que respondieron y se
declara cuáles faltan; si un día se sirve de una copia guardada hace más
de una hora, se declara también.

Fechas: las del calendario de resultados (misma resolución, fail-closed
ante referencias no resueltas). Cada evento se lista por su fecha EX
(ex-dividendo), que es la que marca el calendario del día; la fecha de
pago se muestra cuando NASDAQ la da.

NO es de esta herramienta: los dividendos de la cartera o la cuenta del
usuario («mis dividendos», «qué me pagan», ruta de cuenta), el dividendo
de una empresa concreta en otra fecha (ruta de métricas), ni el calendario
de resultados (ruta de earnings).
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import date, datetime, timedelta

from app.core.i18n import current_language_is_english as _english
from app.core.local_date import USER_TIMEZONE
from app.schemas import ChatResponse
from app.services.brain_earnings_tool import _fecha, _question_range
from app.services.brain_live_tools import LIVE_FAILURES, _live_calls_allowed
from app.services.connectors.earnings_calendar import fetch_dividends_range

logger = logging.getLogger(__name__)

#: El rango del conector lleva su propio deadline interno de 8 s; este
#: tope exterior cubre el establecimiento de la consulta.
_TIMEOUT_SECONDS = 10.0

_NASDAQ_URL = "https://www.nasdaq.com/market-activity/dividends"
_NASDAQ_NAME = "NASDAQ, calendario de dividendos"
_NASDAQ_NAME_EN = "NASDAQ, dividend calendar"

#: Empresas por día en la respuesta; el resto se resume con «y N más».
_MAX_PER_DAY = 5

_DIVIDEND_WORD_RE = re.compile(r"(?i)\b(?:dividendos?|dividends?)\b")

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

#: No es de esta herramienta: los dividendos de la cuenta/cartera del
#: usuario («mis dividendos», «qué me pagan», «qué cobro»).
_EXCLUDE_RE = re.compile(
    r"(?i)\b(?:cartera|portafolio|posici\w*|portfolio|holdings?|"
    r"mis\s+dividendos|me\s+(?:pagan?|abonan?|ingresan?)|"
    r"(?:cobro|recibo|recibir)\b|my\s+dividends?|"
    r"vend\w*|compr\w*|buy|sell)\b"
)


def _fmt_amount(value: float, english: bool = True) -> str:
    """Importe por acción tal como lo publica NASDAQ (USD), sin ceros de más.

    En español el decimal va con coma («0,26»); en inglés con punto.
    """
    text = f"{value:g}"
    return text if english else text.replace(".", ",")


def _event_label(event: dict, english: bool) -> str:
    symbol = str(event.get("symbol") or "").strip()
    company = str(event.get("company") or "").strip()
    label = f"**{symbol}** ({company})" if company else f"**{symbol}**"
    amount = event.get("amount")
    if amount is not None:
        label += f", {_fmt_amount(float(amount), english)} USD"
    payment = event.get("payment_date")
    if payment:
        try:
            pay_day = date.fromisoformat(str(payment))
        except ValueError:
            pay_day = None
        if pay_day is not None:
            label += f", {'pays' if english else 'pago'} {_fecha(pay_day, english)}"
    return label


def answer_lines(
    result: dict,
    *,
    desde: date,
    hasta: date,
    english: bool,
) -> tuple[list[str], list[dict], list[str], list[str]]:
    """Líneas, citas, días sin respuesta y días servidos de copia guardada."""
    by_day: dict[str, list[dict]] = {}
    for event in result.get("events") or []:
        day_key = str(event.get("date") or "")
        if day_key:
            by_day.setdefault(day_key, []).append(event)

    lines: list[str] = []
    current = desde
    while current <= hasta:
        day_key = current.isoformat()
        events = by_day.get(day_key)
        if events is not None:
            events = sorted(
                events,
                key=lambda e: (e.get("amount") is None, -(e.get("amount") or 0.0)),
            )
            shown = [_event_label(e, english) for e in events[:_MAX_PER_DAY]]
            rest = len(events) - len(shown)
            day_line = f"{_fecha(current, english)}: {', '.join(shown)}"
            if rest > 0:
                day_line += f" … {'and' if english else 'y'} {rest} {'more' if english else 'más'}"
            lines.append(day_line)
        current += timedelta(days=1)

    missing_days: list[str] = []
    for raw_error in result.get("errors") or []:
        day_key = str(raw_error).split(":", 1)[0].strip()
        if day_key and day_key not in by_day:
            missing_days.append(day_key)

    stale = [str(d) for d in result.get("stale_days") or []]
    missing_days = [d for d in missing_days if d not in stale]

    if not lines:
        if english:
            lines.append(
                f"No ex-dividend dates scheduled in the NASDAQ calendar for {_fecha(desde, english)}"
                + (f" to {_fecha(hasta, english)}." if hasta != desde else ".")
            )
        else:
            lines.append(
                f"No hay fechas ex-dividendo en el calendario de NASDAQ para el {_fecha(desde, english)}"
                + (f" al {_fecha(hasta, english)}." if hasta != desde else ".")
            )

    citations = [
        {
            "type": "dividend_calendar",
            "id": "nasdaq:dividend-calendar",
            "title": _NASDAQ_NAME_EN if english else _NASDAQ_NAME,
            "url": _NASDAQ_URL,
        }
    ]
    return lines, citations, missing_days, stale


async def answer_dividend_calendar_question(
    question: str, *, today: date | None = None
) -> ChatResponse | None:
    """Calendario de dividendos con fuente y fecha, o None si no procede.

    ``None`` significa «esta herramienta no se hace cargo»: la pregunta no
    es de calendario de dividendos, es de cuenta/cartera, la referencia
    temporal no se resuelve, o NASDAQ no respondió ningún día; la ruta
    normal responde después.
    """
    text = (question or "").strip()
    if not text or _EXCLUDE_RE.search(text) or _CONCEPT_RE.search(text) or not _DIVIDEND_WORD_RE.search(text):
        return None
    now = today or datetime.now(USER_TIMEZONE).date()
    day_range = _question_range(text, today=now)
    if day_range is None:
        return None
    if not _live_calls_allowed():
        return None
    desde, hasta = day_range
    english = _english()

    try:
        result = await asyncio.wait_for(fetch_dividends_range(desde, hasta), timeout=_TIMEOUT_SECONDS)
    except (TimeoutError, ValueError):
        result = None
    if result is None or result.get("status") == "unavailable":
        sink = LIVE_FAILURES.get()
        if sink is not None:
            sink.append(
                "the NASDAQ dividend calendar" if english else "el calendario de dividendos de NASDAQ"
            )
        return None

    lines, citations, missing_days, stale_days = answer_lines(
        result, desde=desde, hasta=hasta, english=english
    )
    if missing_days:
        days = ", ".join(missing_days)
        if english:
            lines.append(f"Heads-up: NASDAQ did not answer for {days}; only days answered live are shown.")
        else:
            lines.append(
                f"Ojo: NASDAQ no respondió para {days}; solo se muestran los días con respuesta en vivo."
            )
    if stale_days:
        days = ", ".join(stale_days)
        if english:
            lines.append(f"Heads-up: {days} is a saved copy over an hour old; refresh pending or failed.")
        else:
            lines.append(
                f"Ojo: los datos de {days} son una copia guardada hace más de una hora; actualización pendiente o fallida."
            )
    return ChatResponse(
        answer="\n".join(lines),
        sources=citations,
        model="deterministic",
        prompt_version="brain-dividends-v1",
        confidence=0.9,
        llm_trace={"path": "dividend_calendar_live", "provider_calls": 0, "generated": False},
    )


#: Días hacia adelante que se barren para localizar a una empresa (tope
#: del conector por consulta).
_COMPANY_SCAN_DAYS = 31

#: «¿Cuándo paga/reparte dividendo <empresa>?» es por empresa, no de
#: calendario: exige «cuándo» (o «when») y empresa del maestro.
_WHEN_RE = re.compile(r"(?i)\b(?:cu[aá]ndo|when)\b")


async def answer_dividend_company_question(
    db, question: str, *, today: date | None = None
) -> ChatResponse | None:
    """«¿Cuándo paga dividendo <empresa>?» con el calendario de NASDAQ.

    Resuelve la empresa por el maestro (``companies_named_in``) y busca su
    ticker en el calendario de fechas ex-dividendo de los próximos
    ``_COMPANY_SCAN_DAYS`` días. Si no aparece, lo declara (avisar en vez
    de ocultar), nunca inventa una fecha; si NASDAQ no responde,
    fail-closed (``None``) con aviso en vivo.

    ``None`` significa «esta herramienta no se hace cargo»: no hay
    «cuándo», la pregunta trae referencia temporal (entonces es de
    calendario y la atiende ``answer_dividend_calendar_question``), no hay
    empresa del maestro, hay varias y elegir sería inventar, o NASDAQ no
    respondió ningún día.
    """
    text = (question or "").strip()
    if not text or _EXCLUDE_RE.search(text) or not _DIVIDEND_WORD_RE.search(text):
        return None
    if not _WHEN_RE.search(text):
        # Las formas conceptuales («qué es el dividendo de…») no llevan
        # «cuándo»: ya caen aquí; la guarda conceptual vive en la ruta de
        # calendario, que es la que por defecto vuelca el día de hoy.
        return None
        return None
    now = today or datetime.now(USER_TIMEZONE).date()
    if _question_range(text, today=now) is not None:
        # Referencia temporal resoluble: es pregunta de calendario.
        return None

    from app.services.company_catalog import all_companies
    from app.services.company_names import companies_named_in

    named = companies_named_in(text, all_companies(db))
    companies = [c for c in named.companies if c.ticker]
    if len(companies) != 1:
        # Sin empresa, o varias: elegir sería inventar la compañía.
        return None
    company = companies[0]
    if not _live_calls_allowed():
        return None
    english = _english()
    hasta = now + timedelta(days=_COMPANY_SCAN_DAYS - 1)

    try:
        result = await asyncio.wait_for(fetch_dividends_range(now, hasta), timeout=_TIMEOUT_SECONDS)
    except (TimeoutError, ValueError):
        result = None
    if result is None or result.get("status") == "unavailable":
        sink = LIVE_FAILURES.get()
        if sink is not None:
            sink.append(
                "the NASDAQ dividend calendar" if english else "el calendario de dividendos de NASDAQ"
            )
        return None

    ticker = str(company.ticker).upper()
    name = str(company.name or ticker)
    hits = sorted(
        (e for e in result.get("events") or [] if str(e.get("symbol") or "").upper() == ticker),
        key=lambda e: str(e.get("date") or ""),
    )
    if hits:
        first = hits[0]
        day = date.fromisoformat(str(first["date"]))
        amount = first.get("amount")
        amount_part = f", {_fmt_amount(float(amount), english)} USD" if amount is not None else ""
        payment = first.get("payment_date")
        pay_part = ""
        if payment:
            try:
                pay_day = date.fromisoformat(str(payment))
            except ValueError:
                pay_day = None
            if pay_day is not None:
                pay_part = f"; {'payment' if english else 'pago'} {_fecha(pay_day, english)}"
        if english:
            line = (
                f"**{name} ({ticker})** goes ex-dividend on {_fecha(day, english)}{amount_part}"
                f"{pay_part}, according to the NASDAQ calendar."
            )
        else:
            line = (
                f"**{name} ({ticker})** tiene fecha ex-dividendo el {_fecha(day, english)}{amount_part}"
                f"{pay_part}, según el calendario de NASDAQ."
            )
    elif english:
        line = (
            f"**{name} ({ticker})** is not in the NASDAQ ex-dividend calendar for the next "
            f"{_COMPANY_SCAN_DAYS} days (checked today, {_fecha(now, english)})."
        )
    else:
        line = (
            f"**{name} ({ticker})** no aparece en el calendario de fechas ex-dividendo de NASDAQ de "
            f"los próximos {_COMPANY_SCAN_DAYS} días (consultado hoy, {_fecha(now, english)})."
        )

    lines = [line]
    missing = [str(e).split(":", 1)[0].strip() for e in result.get("errors") or []]
    stale = {str(d) for d in result.get("stale_days") or []}
    missing = [d for d in missing if d and d not in stale]
    if missing:
        days = ", ".join(missing)
        if english:
            lines.append(
                f"Heads-up: NASDAQ did not answer for {days}; the company could go ex-dividend on a day with no answer."
            )
        else:
            lines.append(
                f"Ojo: NASDAQ no respondió para {days}; la empresa podría tener fecha ex-dividendo en un día sin respuesta."
            )
    if stale:
        days = ", ".join(sorted(stale))
        if english:
            lines.append(f"Heads-up: {days} is a saved copy over an hour old; refresh pending or failed.")
        else:
            lines.append(
                f"Ojo: los datos de {days} son una copia guardada hace más de una hora; actualización pendiente o fallida."
            )
    citations = [
        {
            "type": "dividend_calendar",
            "id": "nasdaq:dividend-calendar",
            "title": _NASDAQ_NAME_EN if english else _NASDAQ_NAME,
            "url": _NASDAQ_URL,
        }
    ]
    return ChatResponse(
        answer="\n".join(lines),
        sources=citations,
        model="deterministic",
        prompt_version="brain-dividends-v1",
        confidence=0.9,
        llm_trace={"path": "dividend_company_live", "provider_calls": 0, "generated": False},
    )
