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

#: No es de esta herramienta: los dividendos de la cuenta/cartera del
#: usuario («mis dividendos», «qué me pagan», «qué cobro»).
_EXCLUDE_RE = re.compile(
    r"(?i)\b(?:cartera|portafolio|posici\w*|portfolio|holdings?|"
    r"mis\s+dividendos|me\s+(?:pagan?|abonan?|ingresan?)|"
    r"(?:cobro|recibo|recibir)\b|my\s+dividends?|"
    r"vend\w*|compr\w*|buy|sell)\b"
)


def _fmt_amount(value: float) -> str:
    """Importe por acción tal como lo publica NASDAQ (USD), sin ceros de más."""
    return f"{value:g}"


def _event_label(event: dict, english: bool) -> str:
    symbol = str(event.get("symbol") or "").strip()
    company = str(event.get("company") or "").strip()
    label = f"**{symbol}** ({company})" if company else f"**{symbol}**"
    amount = event.get("amount")
    if amount is not None:
        label += f", {_fmt_amount(float(amount))} USD"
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
    if not text or _EXCLUDE_RE.search(text) or not _DIVIDEND_WORD_RE.search(text):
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
