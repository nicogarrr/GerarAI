"""Herramienta de calendario de bolsas del Cerebro: ¿abre tal día?

Responde preguntas de apertura de mercado («¿abre hoy Wall Street?»,
«¿está abierta mañana la bolsa de Madrid?», «¿es festivo en Londres el 26
de diciembre?») con los calendarios oficiales ya usados por el refresco
(``market_calendar``, exchange_calendars: Bolsa de Madrid, NYSE y Londres).
Datos reales con fuente citada; composición DETERMINISTA (sin LLM).

Fail-closed: si la pregunta no es de calendario de bolsas, o pide una
fecha fuera del calendario (más allá de dos años vista), devuelve ``None``
y la ruta normal responde. Nunca se adivina una bolsa ni una fecha.

No es de esta herramienta: el nivel de un índice (herramienta de índices
en vivo), el régimen de mercado (ruta de régimen) ni las operaciones del
tenant (rutas de cuenta).
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta

from app.core.i18n import current_language_is_english as _english
from app.core.local_date import USER_TIMEZONE
from app.schemas import ChatResponse
from app.services.market_calendar import is_market_open_day

logger = logging.getLogger(__name__)

#: Bolsas soportadas por el calendario oficial del refresco: patrón sobre
#: la pregunta, código MIC y nombre para mostrar.
_EXCHANGES: tuple[tuple[re.Pattern[str], str, str, str], ...] = (
    (
        re.compile(r"(?i)\bmadrid\b|\bbme\b|\bibex\b|\bespañ(?:a|ol)\b"),
        "XMAD",
        "Bolsa de Madrid",
        "Bolsa de Madrid",
    ),
    (
        re.compile(
            r"(?i)\bwall\s+street\b|\bnueva\s+york\b|\bnyse\b|\bnasdaq\b|\bee\s?uu\b|\busa\b|\bnew\s+york\b"
        ),
        "XNYS",
        "Nueva York (NYSE)",
        "New York (NYSE)",
    ),
    (re.compile(r"(?i)\blondres\b|\blse\b|\bftse\b|\blondon\b"), "XLON", "Londres (LSE)", "London (LSE)"),
)

#: Intención de calendario: abrir/cerrar/festivo sobre una bolsa o «el mercado».
_ASK_RE = re.compile(
    r"(?i)\b(?:abre|abiert[oa]s?|cerrad[oa]s?|cierre|festivo|festivos|"
    r"open|closed|holiday|holidays|trading\s+day)\b"
)
_MARKET_WORD_RE = re.compile(r"(?i)\b(?:bolsa|mercado|market|exchange|parqué|parquet)\b")

#: Lo que NO es calendario: operaciones o datos del tenant, niveles,
#: noticias o régimen. Esas preguntas tienen sus rutas.
_EXCLUDE_RE = re.compile(
    r"(?i)\b(?:cartera|portfolio|posici[oó]n|compr\w*|vend\w*|buy|sell|"
    r"tesis|dividendo|resultados|earnings|nivel|puntos|cotiza\w*|"
    r"r[eé]gimen|regime|riesgo|noticias?|news)\b"
)

_RELATIVE_DAYS: tuple[tuple[re.Pattern[str], int], ...] = (
    (re.compile(r"(?i)\bpasado\s+mañana\b|\bday\s+after\s+tomorrow\b"), 2),
    (re.compile(r"(?i)\bmañana\b|\btomorrow\b"), 1),
    (re.compile(r"(?i)\bhoy\b|\btoday\b"), 0),
)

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


def _question_date(text: str, *, today: date) -> date | None:
    """Fecha pedida: relativa (hoy/mañana) o explícita «25 de diciembre»."""
    match = _EXPLICIT_DATE_RE.search(text)
    if match is not None:
        raw_month = (match.group("month") or match.group("month2") or "").lower()
        month = _MONTHS.get(raw_month)
        if month is None:
            return None
        day_num = int(match.group("day") or match.group("day2"))
        year = int(match.group("year") or match.group("year2") or today.year)
        try:
            return date(year, month, day_num)
        except ValueError:
            return None
    for pattern, offset in _RELATIVE_DAYS:
        if pattern.search(text):
            return today + timedelta(days=offset)
    return today


def answer_market_hours_question(question: str, *, today: date | None = None) -> ChatResponse | None:
    """¿Abre la bolsa ese día? Con calendario oficial, o None si no procede.

    ``None`` significa «esta herramienta no se hace cargo»: la pregunta no
    es de apertura de mercado, es de cuenta/nivel/régimen, o la fecha cae
    fuera del calendario oficial; la ruta normal responde después.
    """
    text = (question or "").strip()
    if not text or _EXCLUDE_RE.search(text) or not _ASK_RE.search(text):
        return None
    named = [entry for entry in _EXCHANGES if entry[0].search(text)]
    if not named and not _MARKET_WORD_RE.search(text):
        return None
    exchanges = named or list(_EXCHANGES)
    now = today or datetime.now(USER_TIMEZONE).date()
    day = _question_date(text, today=now)
    if day is None:
        return None
    english = _english()

    lines: list[str] = []
    sources: list[dict] = []
    try:
        for _pattern, code, name_es, name_en in exchanges:
            open_day = is_market_open_day(code, day)
            name = name_en if english else name_es
            fecha = _fecha(day, english)
            if english:
                state = "is open (trading day)" if open_day else "is closed (weekend or official holiday)"
                lines.append(f"**{name}**: {state} on {fecha}.")
            else:
                state = "abre (día de sesión)" if open_day else "no abre (fin de semana o festivo oficial)"
                lines.append(f"**{name}**: {fecha} {state}.")
            sources.append(
                {
                    "type": "market_calendar",
                    "id": f"{code}:{day.isoformat()}",
                    "title": f"Official trading calendar {code} · exchange_calendars"
                    if english
                    else f"Calendario oficial de sesiones {code} · exchange_calendars",
                }
            )
    except ValueError:
        # Fecha fuera del calendario oficial (más de dos años vista): la
        # pregunta sigue a la ruta normal, nunca se adivina.
        return None
    return ChatResponse(
        answer="\n".join(lines),
        sources=sources,
        model="deterministic",
        prompt_version="brain-market-hours-v1",
        confidence=0.9,
        llm_trace={"path": "market_hours", "provider_calls": 0, "generated": False},
    )
