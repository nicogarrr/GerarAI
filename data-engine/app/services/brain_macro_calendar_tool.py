"""Cerebro: calendario macro oficial de EE. UU. (FOMC + BLS) en vivo.

El conector oficial del BLS (ICS) y el calendario del FOMC alimentan la
ruta API ``/macro-calendar`` vía ``macro_calendar_service``, pero el
Cerebro no la leía: «¿cuándo sale el próximo dato de empleo de EE. UU.?»
caía en la ruta general. Esta herramienta responde solo preguntas de
FECHA/calendario con el calendario oficial pedido en el momento.

Reglas:
- Determinista (sin LLM): próximas publicaciones con título, fecha, hora
  ET si la fuente la da y fuente oficial citada. Nunca se inventa una
  fecha: todo sale de ``get_macro_events``.
- La puerta exige INTENCIÓN de publicación/reunión junto al tema macro:
  «cuándo vence mi opción sobre el IPC» o «fecha de pago del dividendo
  de Fed Ex» -> ``None`` (FedEx no es la Fed; vencimientos y dividendos
  no son este calendario). Temas Fed no cubiertos (balance, actas,
  minutes, beige book) -> ``None``: no podemos dar su fecha y no se
  responde con otra.
- Solo fechas, nunca valores: «¿a cuánto está el CPI?» -> ``None`` (este
  calendario no trae cifras, y una respuesta de calendario no debe
  aparentar que sí). Conceptos («qué es el FOMC»), predicciones («cuándo
  bajará la Fed los tipos»), macro europea («¿cuándo se reúne el BCE?»)
  y resultados de empresas -> ``None``: no es la pregunta de esta
  herramienta.
- El calendario oficial llega hasta ``covered_until``: si la ventana
  consultada lo supera, la respuesta lo declara (no se puede afirmar que
  no haya más publicaciones). Si la fuente DEL TIPO PEDIDO está caída,
  ``None`` fail-closed; si está en ``partial`` y no hay evento del tipo
  en el tramo cubierto, se dice «no consta en el tramo cubierto hasta
  X», nunca «no hay publicaciones». Si TODAS caen, ``None`` con el aviso
  en ``LIVE_FAILURES`` y la ruta normal responde después.
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import UTC, date, datetime

from app.core.i18n import current_language_is_english as _english
from app.schemas import ChatResponse
from app.services.brain_live_tools import LIVE_FAILURES, _live_calls_allowed
from app.services.date_format import readable_date
from app.services.macro_calendar_service import get_macro_events

logger = logging.getLogger(__name__)

_CALENDAR_TIMEOUT_SECONDS = 8.0
_WINDOW_DAYS = 62
_MAX_EVENTS_GENERIC = 5
_MAX_EVENTS_KIND = 3

_RELEASE_INTENT_RE = re.compile(
    r"(?i)\bpr[óo]xim|\bnext\b|\bupcoming\b|\bcalendario\b|\bcalendar\b"
    r"|\bfechas?\b|\bdate(?:s)?\b|\bschedule[sd]?\b|\bsale[mn]?\b|\bsaldr[áa]\b"
    r"|\bse\s+publica[mn]?\b|\bpublica(?:n|r[áa])?\b|\bpublicaci[oó]n(?:es)?\b"
    r"|\brelease[sd]?\b|\breuni[oó]n(?:es)?\b|\bse\s+re[úu]ne[mn]?\b|\bmeetings?\b"
    r"|\banunci(?:a|o|ar)\b|\bannounce[sd]?\b"
)
_US_MACRO_RE = re.compile(
    r"(?i)\bbls\b|\bfomc\b|\bfed\b|\breserva\s+federal\b|\bfederal\s+reserve\b"
    r"|\bcpi\b|\bipc\b|\bppi\b|\bipp\b|\bjolts\b|\beci\b"
    r"|\bn[óo]minas?\b|\bnonfarm\b|\bpayrolls?\b|\bjobs\s+report\b|\bjob\s+openings\b"
    r"|\binforme\s+de\s+empleo\b|\bofertas\s+de\s+empleo\b|\bcostes\s+laborales\b"
    r"|\bemployment\b|\blabo[u]?r\b"
    r"|\binflaci[oó]n\b|\binflation\b"
    r"|\bee\.?\s?uu\.?\b|\beeuu\b|\bu\.s\.?\b|\bestados\s+unidos\b|\bunited\s+states\b"
)
_CONCEPT_RE = re.compile(
    r"(?i)\bqu[eé]\s+(?:es|significa|son)\b|\bwhat(?:'s|\s+is|\s+are)\b|\bpara\s+qu[eé]\s+sirve\b"
)
_VALUE_RE = re.compile(
    r"(?i)\ba\s+cu[áa]nto\b|\bcu[áa]nto\s+(?:es|est[áa]|fue|marca)\b|\bhow\s+much\b"
    r"|\bcurrent(?:ly)?\b|\bactual\b|\b[úu]ltimo\s+dato\b|\blast\s+(?:reading|figure|print)\b"
    r"|\bvalor\s+(?:actual|de)\b|\bnivel\s+actual\b"
)
_PREDICTION_RE = re.compile(
    r"(?i)\bbajar[áa]\b|\bsubir[áa]\b|\brecortar[áa]\b|\bmantendr[áa]\b|\bhar[áa]\s+la\s+fed\b"
    r"|\bwill\s+(?:\w+\s+){0,3}(?:cut|raise|hike|hold|lower)\b"
)
_EUROPE_RE = re.compile(
    r"(?i)\bbce\b|\becb\b|\beurozona\b|\bzona\s+euro\b|\beuro\s+[áa]rea\b"
    r"|\beur[íi]bor\b|\bbanco\s+central\s+europeo\b"
)
_EARNINGS_RE = re.compile(r"(?i)\bresultados\b|\bearnings\b")
_CORPORATE_RE = re.compile(
    r"(?i)\bfed\s*-?\s*ex\b|\bfedex\b|\bdividendos?\b|\bdividends?\b"
    r"|\bopci[oó]n(?:es)?\b|\boptions?\b|\bvencimientos?\b|\bexpir"
)
_UNCOVERED_TOPIC_RE = re.compile(
    r"(?i)\bbalance\b|\bactas\b|\bminutes\b|\bbeige\s+book\b|\bh\.4\.1\b|\bdot\s*plot\b"
)

# Orden: los solapados primero (JOLTS lleva «ofertas de empleo» y ECI
# «employment cost» dentro; si employment fuera antes se los quedaría).
_KIND_RES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("fomc", re.compile(r"(?i)\bfomc\b|\bfed\b|\breserva\s+federal\b|\bfederal\s+reserve\b")),
    ("jolts", re.compile(r"(?i)\bjolts\b|\bofertas\s+de\s+empleo\b|\bjob\s+openings\b")),
    ("eci", re.compile(r"(?i)\beci\b|\bcostes\s+laborales\b|\bemployment\s+cost\b")),
    ("cpi", re.compile(r"(?i)\bcpi\b|\bipc\b|\binflaci[oó]n\b|\binflation\b")),
    ("ppi", re.compile(r"(?i)\bppi\b|\bipp\b|\bprecios\s+al\s+productor\b|\bproducer\s+price\b")),
    (
        "employment",
        re.compile(
            r"(?i)\bn[óo]minas?\b|\bnonfarm\b|\bpayrolls?\b|\bjobs?\b"
            r"|\bempleo\b|\bemployment\b|\blabor\b|\blabour\b"
        ),
    ),
)

_TITLE_EN = {
    "fomc": "FOMC meeting (rate decision)",
    "cpi": "US CPI (inflation)",
    "employment": "US Employment Situation report",
    "ppi": "US PPI (producer prices)",
    "jolts": "JOLTS job openings",
    "eci": "Employment Cost Index",
}
_RELEASE_ES = {
    "fomc": "reuniones del FOMC",
    "cpi": "IPC de EE. UU. (inflación)",
    "employment": "informe de empleo de EE. UU.",
    "ppi": "IPP de EE. UU. (precios al productor)",
    "jolts": "JOLTS (ofertas de empleo)",
    "eci": "índice de costes laborales",
}
_RELEASE_EN = {
    "fomc": "FOMC meeting",
    "cpi": "US CPI",
    "employment": "US Employment Situation report",
    "ppi": "US PPI",
    "jolts": "JOLTS job openings",
    "eci": "Employment Cost Index",
}


_FOMC_SOURCE_NEEDLE = "Reserva Federal"
_BLS_SOURCE_NEEDLE = "BLS"


def _source_for_kind(sources: list[dict], kind: str | None) -> dict | None:
    """Fuente oficial del tipo pedido (FOMC -> Reserva Federal, resto -> BLS)."""
    if kind is None:
        return None
    needle = _FOMC_SOURCE_NEEDLE if kind == "fomc" else _BLS_SOURCE_NEEDLE
    for source in sources:
        name = source.get("name")
        if name is not None and needle in name:
            return source
    return None


def _kind_for(text: str) -> str | None:
    for kind, pattern in _KIND_RES:
        if pattern.search(text):
            return kind
    return None


def _event_line(event: dict, en: bool) -> str:
    title = event.get("title") or ""
    kind = event.get("kind")
    if en and kind in _TITLE_EN:
        title = _TITLE_EN[kind]
    if en:
        when = readable_date(event.get("date"), "en")
    else:
        when = readable_date(event.get("date"))
    time_et = event.get("time_et")
    if time_et:
        when = f"{when}, {time_et} ET"
    source = event.get("source") or ""
    if en:
        return f"- {title}: {when} (official source: {source})."
    return f"- {title}: {when} (fuente oficial: {source})."


async def _fetch_window(start: date, end: date) -> dict | None:
    """Ventana del calendario con tope duro; cualquier fallo devuelve None."""
    try:
        return await asyncio.wait_for(get_macro_events(start, end), timeout=_CALENDAR_TIMEOUT_SECONDS)
    except Exception:  # noqa: BLE001 - el calendario caído no rompe el chat
        logger.warning("macro calendar fetch failed", exc_info=True)
        return None


async def answer_macro_calendar_question(question: str) -> ChatResponse | None:
    """Próximas fechas oficiales del calendario macro de EE. UU., o ``None``.

    ``None`` significa «esta herramienta no se hace cargo»: no es pregunta
    de fechas macro de EE. UU., es de valores/concepto/predicción/europa,
    o las fuentes oficiales no respondieron; la ruta normal contesta después.
    """
    if not question or not question.strip():
        return None
    text = question.strip()
    if not _live_calls_allowed():
        return None
    if not _RELEASE_INTENT_RE.search(text) or not _US_MACRO_RE.search(text):
        return None
    if (
        _CONCEPT_RE.search(text)
        or _VALUE_RE.search(text)
        or _PREDICTION_RE.search(text)
        or _EUROPE_RE.search(text)
        or _EARNINGS_RE.search(text)
        or _CORPORATE_RE.search(text)
        or _UNCOVERED_TOPIC_RE.search(text)
    ):
        return None

    en = _english()
    kind = _kind_for(text)
    today = datetime.now(UTC).date()
    end = date.fromordinal(today.toordinal() + _WINDOW_DAYS)
    payload = await _fetch_window(today, end)
    if payload is None or payload.get("status") == "unavailable":
        sink = LIVE_FAILURES.get()
        if sink is not None:
            sink.append(
                "the official US macro calendar (FOMC and BLS)"
                if en
                else "el calendario macro oficial de EE. UU. (FOMC y BLS)"
            )
        return None

    sources = payload.get("sources") or []
    all_events = payload.get("events") or []
    kind_source = _source_for_kind(sources, kind)
    if kind_source is not None and kind_source.get("status") == "unavailable":
        # La fuente oficial del tipo pedido no respondió: fail-closed, la
        # ruta normal contesta con el aviso de fallo en vivo. Responder con
        # el calendario a medias aparentaría cobertura que no hay.
        sink = LIVE_FAILURES.get()
        if sink is not None:
            sink.append(
                f"the official {kind_source['name']} calendar"
                if en
                else f"el calendario oficial de {kind_source['name']}"
            )
        return None
    events = [e for e in all_events if kind is None or e.get("kind") == kind]
    events = events[: _MAX_EVENTS_KIND if kind else _MAX_EVENTS_GENERIC]

    parts: list[str] = []
    if events:
        if kind:
            if en:
                parts.append(f"Next official {_RELEASE_EN[kind]} dates:")
            else:
                parts.append(f"Próximas fechas oficiales de {_RELEASE_ES[kind]}:")
        else:
            parts.append(
                "Next official US macro calendar dates (FOMC and BLS):"
                if en
                else "Próximas fechas oficiales del calendario macro de EE. UU. (FOMC y BLS):"
            )
        parts.extend(_event_line(event, en) for event in events)
    else:
        kind_partial = kind_source is not None and kind_source.get("status") == "partial"
        if kind and kind_partial and kind_source.get("covered_until") and en:
            parts.append(
                f"No {_RELEASE_EN[kind]} appears in the covered stretch of the official "
                f"calendar, which only goes as far as "
                f"{readable_date(kind_source['covered_until'], 'en')}; beyond that date "
                "it cannot be ruled out that one exists."
            )
        elif kind and kind_partial and kind_source.get("covered_until"):
            parts.append(
                f"No consta ninguna publicación de {_RELEASE_ES[kind]} en el tramo "
                f"cubierto del calendario oficial, que llega hasta el "
                f"{readable_date(kind_source['covered_until'])}; más allá de esa fecha "
                "no se puede descartar que haya una."
            )
        elif kind and en:
            parts.append(
                f"There are no scheduled releases for {_RELEASE_EN[kind]} between "
                f"{readable_date(payload.get('from'), 'en')} and "
                f"{readable_date(payload.get('to'), 'en')} in the official calendar."
            )
        elif kind:
            parts.append(
                f"No hay publicaciones programadas de {_RELEASE_ES[kind]} "
                f"entre el {readable_date(payload.get('from'))} y el "
                f"{readable_date(payload.get('to'))} en el calendario oficial."
            )
        elif en:
            parts.append(
                f"There are no scheduled releases between "
                f"{readable_date(payload.get('from'), 'en')} and "
                f"{readable_date(payload.get('to'), 'en')} in the official calendar."
            )
        else:
            parts.append(
                f"No hay publicaciones programadas entre el "
                f"{readable_date(payload.get('from'))} y el "
                f"{readable_date(payload.get('to'))} en el calendario oficial."
            )

    citations: list[dict] = []
    for source in sources:
        if source.get("status") == "unavailable":
            if en:
                parts.append(f"{source['name']} did not answer right now; its dates are not shown.")
            else:
                parts.append(f"{source['name']} no responde ahora mismo; sus fechas no se muestran.")
            continue
        covered_until = source.get("covered_until")
        if source.get("status") == "partial" and covered_until:
            if en:
                parts.append(
                    f"The official {source['name']} calendar only goes as far as "
                    f"{readable_date(covered_until, 'en')}; beyond that date it cannot be "
                    "ruled out that more releases exist."
                )
            else:
                parts.append(
                    f"El calendario oficial de {source['name']} solo llega hasta el "
                    f"{readable_date(covered_until)}; más allá de esa fecha no se puede "
                    "descartar que haya más publicaciones."
                )
        url = source.get("url")
        if url:
            citations.append(
                {
                    "type": "macro_calendar",
                    "id": f"macro_calendar:{source.get('name')}",
                    "title": f"{source.get('name')} (official calendar)",
                    "url": url,
                }
            )
    if en:
        parts.append("Official calendars queried right now; always confirm the time zone (ET).")
    else:
        parts.append("Calendarios oficiales consultados ahora mismo; horas en horario del este (ET).")
    return ChatResponse(
        answer="\n".join(parts),
        sources=citations,
        model="deterministic",
        prompt_version="brain-macro-calendar-v1",
        confidence=0.9,
        llm_trace={"path": "macro_calendar_live", "provider_calls": 0, "generated": False},
    )
