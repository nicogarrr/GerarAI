"""Herramienta del calendario de salidas a bolsa (IPOs) del Cerebro, con cita.

Responde «¿qué IPOs hay esta semana?», «¿qué salidas a bolsa hay este
mes?», «any IPOs next week?»... con el calendario público de IPOs de
NASDAQ pedido EN VIVO (conector ``ipo_calendar``, mensual, sin clave).
Composición DETERMINISTA (sin LLM): cada salida con su fecha (la PREVISTA
por la fuente, que puede moverse: se dice «prevista», nunca se corrige ni
se estima), su mercado y su precio/rango si la fuente lo publica.

Cobertura declarada (avisar en vez de ocultar): solo mercados de EE. UU.
que NASDAQ publica; la respuesta lo dice. Si NASDAQ no responde el mes (o
los meses) del rango, fail-closed (``None`` y la ruta normal sigue, con el
aviso en vivo ``LIVE_FAILURES`` cableado en ``chat_service.answer``); si
responde un mes y no el otro, se responde con el que respondió y se
declara el que falta. Mes servido de copia guardada: se declara su edad.

Fechas: misma resolución que el calendario de resultados (explícita,
relativa, esta semana / la semana que viene), fail-closed ante referencias
no resueltas; se añade «este mes» / «this month» (de hoy a fin de mes).
Un rango a caballo entre dos meses consulta los dos.

NO es de esta herramienta: la salida a bolsa de una empresa concreta sin
fecha («¿cuándo sale a bolsa Stripe?»), comprar o vender en una OPV
(ruta de consejo), ni la rentabilidad de una OPV ya cotizada (mercado).
"""

from __future__ import annotations

import asyncio
import calendar as _calendar
import logging
import re
from datetime import date, datetime, timedelta

from app.core.i18n import current_language_is_english as _english
from app.core.local_date import USER_TIMEZONE
from app.schemas import ChatResponse
from app.services.brain_concept_guard import is_conceptual
from app.services.brain_earnings_tool import _fecha, _question_range
from app.services.brain_live_tools import LIVE_FAILURES, _live_calls_allowed
from app.services.connectors.ipo_calendar import fetch_ipo_month, first_of_month

logger = logging.getLogger(__name__)

_TIMEOUT_SECONDS = 10.0

_NASDAQ_URL = "https://www.nasdaq.com/market-activity/ipos"
_NASDAQ_NAME = "NASDAQ, calendario de salidas a bolsa (cobertura: mercados de EE. UU.)"
_NASDAQ_NAME_EN = "NASDAQ, IPO calendar (coverage: U.S. markets)"

#: Salidas por día en la respuesta; el resto se resume con «y N más».
_MAX_PER_DAY = 5

_IPO_WORD_RE = re.compile(r"(?i)\b(?:ipos?|opvs?|salidas?\s+a\s+bolsa)\b")

_MONTH_THIS_RE = re.compile(r"(?i)\beste\s+mes\b|\bthis\s+month\b")

#: No es de esta herramienta: compraventa ni la cartera del usuario.
_EXCLUDE_RE = re.compile(
    r"(?i)\b(?:cartera|portafolio|posici\w*|portfolio|holdings?|"
    r"vend\w*|compr\w*|buy|sell)\b"
)


def _months_in(desde: date, hasta: date) -> list[date]:
    """Primer día de cada mes que toca el rango (1 o 2)."""
    months = [first_of_month(desde)]
    last = first_of_month(hasta)
    if last != months[0]:
        months.append(last)
    return months


def _question_range_ipo(text: str, *, today: date) -> tuple[date, date] | None:
    """El rango de resultados, más «este mes» (de hoy a fin de mes)."""
    if _MONTH_THIS_RE.search(text):
        last_day = _calendar.monthrange(today.year, today.month)[1]
        return today, date(today.year, today.month, last_day)
    return _question_range(text, today=today)


def _event_label(event: dict, english: bool) -> str:
    symbol = str(event.get("symbol") or "").strip()
    company = str(event.get("company") or "").strip()
    if symbol and company:
        label = f"**{symbol}** ({company})"
    elif company:
        label = f"**{company}**"
    else:
        label = f"**{symbol}**"
    exchange = str(event.get("exchange") or "").strip()
    if exchange:
        label += f", {exchange}"
    price = str(event.get("price") or "").strip()
    if price:
        label += f", {'price' if english else 'precio'} {price} USD"
    return label


def answer_lines(
    events: list[dict],
    *,
    desde: date,
    hasta: date,
    english: bool,
) -> list[str]:
    """Líneas por día para los eventos ya filtrados al rango."""
    by_day: dict[str, list[dict]] = {}
    for event in events:
        day_key = str(event.get("date") or "")
        if day_key:
            by_day.setdefault(day_key, []).append(event)

    lines: list[str] = []
    current = desde
    while current <= hasta:
        day_events = by_day.get(current.isoformat())
        if day_events:
            shown = [_event_label(e, english) for e in day_events[:_MAX_PER_DAY]]
            rest = len(day_events) - len(shown)
            day_line = f"{_fecha(current, english)}: {', '.join(shown)}"
            if rest > 0:
                day_line += f" … {'and' if english else 'y'} {rest} {'more' if english else 'más'}"
            lines.append(day_line)
        current += timedelta(days=1)

    if not lines:
        if english:
            lines.append(
                f"No IPOs scheduled in the NASDAQ calendar for {_fecha(desde, english)}"
                + (f" to {_fecha(hasta, english)}." if hasta != desde else ".")
            )
        else:
            lines.append(
                f"No hay salidas a bolsa previstas en el calendario de NASDAQ para el {_fecha(desde, english)}"
                + (f" al {_fecha(hasta, english)}." if hasta != desde else ".")
            )
    return lines


async def answer_ipo_calendar_question(question: str, *, today: date | None = None) -> ChatResponse | None:
    """Calendario de salidas a bolsa con fuente y fecha, o None si no
    procede.

    ``None`` significa «esta herramienta no se hace cargo»: la pregunta no
    es de calendario de IPOs, es de compraventa/cuenta, la referencia
    temporal no se resuelve, o NASDAQ no respondió ningún mes del rango;
    la ruta normal responde después.
    """
    text = (question or "").strip()
    if not text or _EXCLUDE_RE.search(text) or not _IPO_WORD_RE.search(text):
        return None
    if is_conceptual(text):
        # «Qué es una IPO»: la define el glosario, no el calendario.
        return None
    now = today or datetime.now(USER_TIMEZONE).date()
    day_range = _question_range_ipo(text, today=now)
    if day_range is None:
        return None
    if not _live_calls_allowed():
        return None
    desde, hasta = day_range
    english = _english()

    async def _one_month(month: date) -> tuple[date, dict | None]:
        try:
            return month, await asyncio.wait_for(fetch_ipo_month(month), timeout=_TIMEOUT_SECONDS)
        except (TimeoutError, ValueError):
            return month, None

    # Los meses del rango en paralelo (2 como mucho): en secuencial el peor
    # caso eran 2 x _TIMEOUT_SECONDS.
    results = list(await asyncio.gather(*(_one_month(m) for m in _months_in(desde, hasta))))

    answered = [(m, r) for m, r in results if r is not None and r.get("status") != "unavailable"]
    if not answered:
        sink = LIVE_FAILURES.get()
        if sink is not None:
            sink.append(
                "the NASDAQ IPO calendar" if english else "el calendario de salidas a bolsa de NASDAQ"
            )
        return None

    # Solo eventos con fecha (la fuente a veces no la publica aún);
    # answer_lines los agrupa por día y solo muestra los del rango.
    events: list[dict] = [
        event for _month, result in answered for event in result.get("events") or [] if event.get("date")
    ]

    lines = answer_lines(events, desde=desde, hasta=hasta, english=english)

    failed_months = [m for m, r in results if r is None or r.get("status") == "unavailable"]
    if failed_months:
        months_txt = ", ".join(m.strftime("%Y-%m") for m in failed_months)
        if english:
            lines.append(
                f"Heads-up: NASDAQ did not answer for {months_txt}; only months answered live are shown."
            )
        else:
            lines.append(
                f"Ojo: NASDAQ no respondió para {months_txt}; solo se muestran los meses con respuesta en vivo."
            )
    stale_months = [m for m, r in answered if r.get("stale")]
    if stale_months:
        months_txt = ", ".join(m.strftime("%Y-%m") for m in stale_months)
        if english:
            lines.append(f"Heads-up: {months_txt} is a saved copy; refresh pending or failed.")
        else:
            lines.append(
                f"Ojo: los datos de {months_txt} son una copia guardada; actualización pendiente o fallida."
            )
    if english:
        lines.append(
            "Coverage: U.S. markets only, as published by NASDAQ; dates are the source's expected dates and can move."
        )
    else:
        lines.append(
            "Cobertura: solo mercados de EE. UU. según NASDAQ; las fechas son las previstas por la fuente y pueden moverse."
        )

    citations = [
        {
            "type": "ipo_calendar",
            "id": "nasdaq:ipo-calendar",
            "title": _NASDAQ_NAME_EN if english else _NASDAQ_NAME,
            "url": _NASDAQ_URL,
        }
    ]
    return ChatResponse(
        answer="\n".join(lines),
        sources=citations,
        model="deterministic",
        prompt_version="brain-ipo-v1",
        confidence=0.9,
        llm_trace={"path": "ipo_calendar_live", "provider_calls": 0, "generated": False},
    )
