"""Herramienta del calendario de resultados (earnings) del Cerebro, con cita.

Responde «¿qué resultados se publican hoy?», «¿qué empresas presentan
resultados mañana?», «earnings this week»... con el calendario público de
NASDAQ pedido EN VIVO (conector ``earnings_calendar``, sin clave), día a
día. Composición DETERMINISTA (sin LLM): cada día con su fecha y sus
empresas; nunca una cifra sin fecha.

Degradación honesta (avisar en vez de ocultar): si NASDAQ no responde
ningún día, fail-closed (``None`` y la ruta normal sigue, con el aviso de
fallo en vivo ``LIVE_FAILURES`` cableado en ``chat_service.answer``); si
solo fallan algunos días, se responde con los que respondieron y se
declara cuáles faltan; si un día se sirve de una copia guardada hace más
de una hora, se declara también.

Fechas: explícita («el 15 de diciembre»), relativa (hoy/mañana/pasado
mañana) o semana (esta semana / la semana que viene); sin referencia, se
entiende «hoy» solo si la pregunta pide una lista («qué resultados
hay»). Una referencia no resuelta (día de la semana, «próximo» suelto,
festividad por nombre) o un «cuándo» sin fecha (pregunta por empresa, no
por calendario) devuelven None: nunca se responde por hoy con aspecto de
oficial.

NO es de esta herramienta: la cifra de resultados de una empresa concreta
(ruta de métricas), los resultados de la cartera o la cuenta del usuario,
los dividendos, los resultados ya publicados («últimos resultados») ni
«resultado» en sentido no financiero (partido, elecciones, examen).
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import date, datetime, timedelta

from app.core.i18n import current_language_is_english as _english
from app.core.local_date import USER_TIMEZONE
from app.schemas import ChatResponse
from app.services.brain_concept_guard import is_conceptual
from app.services.brain_live_tools import LIVE_FAILURES, _live_calls_allowed
from app.services.connectors.earnings_calendar import fetch_earnings_range

logger = logging.getLogger(__name__)

#: El rango del conector lleva su propio deadline interno de 8 s; este
#: tope exterior cubre el establecimiento de la consulta.
_TIMEOUT_SECONDS = 10.0

_NASDAQ_URL = "https://www.nasdaq.com/market-activity/earnings"
_NASDAQ_NAME = "NASDAQ, calendario de resultados"
_NASDAQ_NAME_EN = "NASDAQ, earnings calendar"

#: Empresas por día en la respuesta; el resto se resume con «y N más».
_MAX_PER_DAY = 5

_EARNINGS_WORD_RE = re.compile(r"(?i)\b(?:resultados|earnings)\b")

#: Pregunta de lista de calendario («qué resultados hay», «what earnings
#: are there»): permite entender «hoy» sin referencia temporal explícita.
_LIST_ASK_RE = re.compile(
    r"(?i)\b(?:qu[eé]|cu[aá]les|which|what|hay|se\s+(?:publican|presentan)|"
    r"salen|tocan|are\s+there)\b"
)

#: «¿Cuándo presenta resultados Apple?» es por empresa, no de calendario:
#: sin referencia temporal resoluble no se contesta por hoy (fail-closed).
_WHEN_RE = re.compile(r"(?i)\b(?:cu[aá]ndo|when)\b")

#: No es de esta herramienta: cartera/cuenta del usuario, resultados ya
#: publicados, dividendos, ni «resultado» no financiero.
_EXCLUDE_RE = re.compile(
    r"(?i)\b(?:cartera|portafolio|posici\w*|portfolio|holdings?|"
    r"dividendo\w*|dividends?|"
    r"[uú]ltim\w+\s+resultados|last\s+(?:quarter|earnings)|"
    r"ha\s+(?:dado|publicado|presentado|reportado)|"
    r"han\s+(?:dado|publicado|presentado|reportado)|"
    r"public[oó]|present[oó]|report[oó]|reported|announced|"
    r"partido|f[uú]tbol|liga|examen|elecciones|election|"
    r"vend\w*|compr\w*|buy|sell)\b"
)

_RELATIVE_DAYS: tuple[tuple[re.Pattern[str], int], ...] = (
    (re.compile(r"(?i)\bpasado\s+mañana\b|\bday\s+after\s+tomorrow\b"), 2),
    (re.compile(r"(?i)\bmañana\b|\btomorrow\b"), 1),
    (re.compile(r"(?i)\bhoy\b|\btoday\b"), 0),
)

_WEEK_THIS_RE = re.compile(r"(?i)\besta\s+semana\b|\bthis\s+week\b")
_WEEK_NEXT_RE = re.compile(r"(?i)\b(?:la\s+)?(?:semana\s+que\s+viene|pr[oó]xima\s+semana)\b|\bnext\s+week\b")

_MONTHS: dict[str, int] = {
    "enero": 1,
    "febrero": 2,
    "marzo": 3,
    "abril": 4,
    "mayo": 5,
    "junio": 6,
    "julio": 7,
    "agosto": 8,
    "septiembre": 9,
    "setiembre": 9,
    "octubre": 10,
    "noviembre": 11,
    "diciembre": 12,
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}
_EXPLICIT_DATE_RE = re.compile(
    r"(?i)\b(?:el\s+)?(?P<day>\d{1,2})\s+de\s+(?P<month>[a-záéíóú]+)(?:\s+de\s+(?P<year>\d{4}))?\b|"
    r"\b(?P<month2>[a-z]+)\s+(?P<day2>\d{1,2})(?:,?\s+(?P<year2>\d{4}))?\b"
)

_WEEKDAYS_ES = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_WEEKDAYS_EN = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTHS_ES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")


def _fecha(day: date, english: bool) -> str:
    if english:
        return f"{_WEEKDAYS_EN[day.weekday()]} {day.strftime('%b')} {day.day}, {day.year}"
    return f"{_WEEKDAYS_ES[day.weekday()]} {day.day} {_MONTHS_ES[day.month - 1]} {day.year}"


#: Referencia temporal que esta herramienta NO resuelve: día de la semana
#: o festividad por nombre, «fin de semana». Con ella presente y sin fecha
#: explícita, responder por «hoy» sería inventar la fecha: fail-closed.
_UNRESOLVED_TEMPORAL_RE = re.compile(
    r"(?i)\b(?:lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"fin\s+de\s+semana|weekend|thanksgiving|navidad|nochebuena|año\s+nuevo|"
    r"new\s+year|christmas|easter|semana\s+santa)\b"
)

#: «Próximo»/«next» suelto («el próximo trimestre») no se resuelve; las
#: semanas («próxima semana», «next week») sí, y se comprueban antes.
_PROXIMO_RE = re.compile(r"(?i)\b(?:pr[oó]xim\w*|next)\b")


def _explicit_date(text: str, *, today: date) -> date | None:
    """Fecha explícita («15 de diciembre», «December 15»), o None.

    Sin año, una fecha ya pasada se entiende del año que viene («1 de
    enero» en diciembre es el próximo 1 de enero).
    """
    match = _EXPLICIT_DATE_RE.search(text)
    if match is None:
        return None
    raw_month = (match.group("month") or match.group("month2") or "").lower()
    month = _MONTHS.get(raw_month)
    if month is None:
        return None
    day_num = int(match.group("day") or match.group("day2"))
    raw_year = match.group("year") or match.group("year2")
    year = int(raw_year) if raw_year else today.year
    try:
        candidate = date(year, month, day_num)
    except ValueError:
        return None
    if raw_year is None and candidate < today:
        try:
            candidate = date(year + 1, month, day_num)
        except ValueError:
            # «29 de febrero» en año bisiesto ya pasado: sin fecha válida
            # no se adivina (fail-closed).
            return None
    return candidate


def _question_range(text: str, *, today: date) -> tuple[date, date] | None:
    """Rango pedido: día (explícito o relativo) o semana; None si no se
    sabe.

    Sin referencia temporal se entiende «hoy» solo si la pregunta pide una
    lista; un «cuándo» suelto es pregunta por empresa y devuelve None.
    """
    explicit = _explicit_date(text, today=today)
    if explicit is not None:
        return explicit, explicit
    if _EXPLICIT_DATE_RE.search(text) is not None:
        # Fecha explícita pero no resoluble (mes desconocido, día inválido).
        return None
    if _UNRESOLVED_TEMPORAL_RE.search(text):
        return None
    if _WEEK_THIS_RE.search(text):
        sunday = today + timedelta(days=6 - today.weekday())
        return today, sunday
    if _WEEK_NEXT_RE.search(text):
        monday = today + timedelta(days=7 - today.weekday())
        return monday, monday + timedelta(days=6)
    for pattern, offset in _RELATIVE_DAYS:
        if pattern.search(text):
            day = today + timedelta(days=offset)
            return day, day
    if _PROXIMO_RE.search(text) or _WHEN_RE.search(text):
        return None
    if _LIST_ASK_RE.search(text):
        return today, today
    return None


def _when_label(raw_time: object, english: bool) -> str | None:
    """Franja de publicación («antes de la apertura»), si se reconoce."""
    value = str(raw_time or "").lower()
    if "pre" in value or "before" in value:
        return "before the open" if english else "antes de la apertura"
    if "after" in value or "post" in value:
        return "after the close" if english else "tras el cierre"
    return None


def _event_label(event: dict, english: bool) -> str:
    symbol = str(event.get("symbol") or "").strip()
    company = str(event.get("company") or "").strip()
    when = _when_label(event.get("time"), english)
    label = f"**{symbol}** ({company})" if company else f"**{symbol}**"
    if when:
        label += f", {when}"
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
                key=lambda e: (e.get("market_cap") is None, -(e.get("market_cap") or 0.0)),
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
                f"No earnings scheduled in the NASDAQ calendar for {_fecha(desde, english)}"
                + (f" to {_fecha(hasta, english)}." if hasta != desde else ".")
            )
        else:
            lines.append(
                f"No hay resultados previstos en el calendario de NASDAQ para el {_fecha(desde, english)}"
                + (f" al {_fecha(hasta, english)}." if hasta != desde else ".")
            )

    citations = [
        {
            "type": "earnings_calendar",
            "id": "nasdaq:earnings-calendar",
            "title": _NASDAQ_NAME_EN if english else _NASDAQ_NAME,
            "url": _NASDAQ_URL,
        }
    ]
    return lines, citations, missing_days, stale


async def answer_earnings_calendar_question(
    question: str, *, today: date | None = None
) -> ChatResponse | None:
    """Calendario de resultados con fuente y fecha, o None si no procede.

    ``None`` significa «esta herramienta no se hace cargo»: la pregunta no
    es de calendario de resultados, es de métrica/cuenta/dividendos, la
    referencia temporal no se resuelve, o NASDAQ no respondió ningún día;
    la ruta normal responde después.
    """
    text = (question or "").strip()
    if not text or _EXCLUDE_RE.search(text) or not _EARNINGS_WORD_RE.search(text):
        return None
    if is_conceptual(text):
        # «Qué es un earnings call»: la define el glosario, no el calendario.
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
        result = await asyncio.wait_for(fetch_earnings_range(desde, hasta), timeout=_TIMEOUT_SECONDS)
    except (TimeoutError, ValueError):
        result = None
    if result is None or result.get("status") == "unavailable":
        sink = LIVE_FAILURES.get()
        if sink is not None:
            sink.append(
                "the NASDAQ earnings calendar" if english else "el calendario de resultados de NASDAQ"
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
        prompt_version="brain-earnings-calendar-v1",
        confidence=0.9,
        llm_trace={"path": "earnings_calendar_live", "provider_calls": 0, "generated": False},
    )


#: Días hacia adelante que se barren para localizar a una empresa (tope
#: del conector por consulta).
_COMPANY_SCAN_DAYS = 31


async def answer_earnings_company_question(
    db, question: str, *, today: date | None = None
) -> ChatResponse | None:
    """«¿Cuándo presenta resultados <empresa>?» con el calendario de NASDAQ.

    Resuelve la empresa por el maestro (``companies_named_in``) y busca su
    ticker en el calendario de los próximos ``_COMPANY_SCAN_DAYS`` días. Si
    no aparece, lo declara (avisar en vez de ocultar), nunca inventa una
    fecha; si NASDAQ no responde, fail-closed (``None``) con aviso en vivo.

    ``None`` significa «esta herramienta no se hace cargo»: no hay
    «cuándo», la pregunta trae referencia temporal (entonces es de
    calendario y la atiende ``answer_earnings_calendar_question``), no hay
    empresa del maestro, hay varias y elegir sería inventar, o NASDAQ no
    respondió ningún día.
    """
    text = (question or "").strip()
    if not text or _EXCLUDE_RE.search(text) or not _EARNINGS_WORD_RE.search(text):
        return None
    if not _WHEN_RE.search(text):
        return None
    now = today or datetime.now(USER_TIMEZONE).date()
    has_temporal = (
        _explicit_date(text, today=now) is not None
        or _EXPLICIT_DATE_RE.search(text) is not None
        or _UNRESOLVED_TEMPORAL_RE.search(text) is not None
        or _WEEK_THIS_RE.search(text) is not None
        or _WEEK_NEXT_RE.search(text) is not None
        or any(pattern.search(text) for pattern, _offset in _RELATIVE_DAYS)
    )
    if has_temporal:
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
        result = await asyncio.wait_for(fetch_earnings_range(now, hasta), timeout=_TIMEOUT_SECONDS)
    except (TimeoutError, ValueError):
        result = None
    if result is None or result.get("status") == "unavailable":
        sink = LIVE_FAILURES.get()
        if sink is not None:
            sink.append(
                "the NASDAQ earnings calendar" if english else "el calendario de resultados de NASDAQ"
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
        when = _when_label(first.get("time"), english)
        when_part = f", {when}" if when else ""
        if english:
            line = (
                f"**{name} ({ticker})** reports earnings on {_fecha(day, english)}{when_part}, "
                f"according to the NASDAQ calendar."
            )
        else:
            line = (
                f"**{name} ({ticker})** presenta resultados el {_fecha(day, english)}{when_part}, "
                f"según el calendario de NASDAQ."
            )
    elif english:
        line = (
            f"**{name} ({ticker})** is not in the NASDAQ earnings calendar for the next "
            f"{_COMPANY_SCAN_DAYS} days (checked today, {_fecha(now, english)})."
        )
    else:
        line = (
            f"**{name} ({ticker})** no aparece en el calendario de resultados de NASDAQ de los "
            f"próximos {_COMPANY_SCAN_DAYS} días (consultado hoy, {_fecha(now, english)})."
        )

    lines = [line]
    missing = [str(e).split(":", 1)[0].strip() for e in result.get("errors") or []]
    stale = {str(d) for d in result.get("stale_days") or []}
    missing = [d for d in missing if d and d not in stale]
    if missing:
        days = ", ".join(missing)
        if english:
            lines.append(
                f"Heads-up: NASDAQ did not answer for {days}; the company could report on a day with no answer."
            )
        else:
            lines.append(
                f"Ojo: NASDAQ no respondió para {days}; la empresa podría presentar en un día sin respuesta."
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
            "type": "earnings_calendar",
            "id": "nasdaq:earnings-calendar",
            "title": _NASDAQ_NAME_EN if english else _NASDAQ_NAME,
            "url": _NASDAQ_URL,
        }
    ]
    return ChatResponse(
        answer="\n".join(lines),
        sources=citations,
        model="deterministic",
        prompt_version="brain-earnings-company-v1",
        confidence=0.9,
        llm_trace={"path": "earnings_company_live", "provider_calls": 0, "generated": False},
    )
