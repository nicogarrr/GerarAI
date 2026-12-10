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
  bajará la Fed los tipos») y resultados de empresas -> ``None``: no es
  la pregunta de esta herramienta.
- Reuniones del BCE, del Banco de Inglaterra, del Banco de Japón y del
  RBA: «¿cuándo se reúne el BCE?» / «when does the Bank of England
  meet?» / «cuándo se reúne el Banco de Japón» / «cuándo se reúne el
  RBA» se responden con el calendario oficial de cada banco (página
  pública HTML, sin clave), nunca con el calendario de EE. UU.
  Preguntas MIXTAS («el BCE y la Fed», «el BCE y el BoE», «el BoJ y la
  Fed») -> ``None``: responder solo una parte sin decirlo sería mentir.
  El euríbor tiene su propia herramienta.
- Decisiones de Norges Bank: «¿cuándo se reúne el Norges Bank?» se
  responde con el calendario oficial (norges-bank.no, HTML público sin
  clave, tag «Policy rate decisions»): cada evento es un bloque
  «news-hit--calendar-event» con enlace, título (marca si hay Monetary
  Policy Report) y dateTime ISO; todos se leen DENTRO del mismo bloque.
- Decisiones del Riksbank: «¿cuándo se reúne el Riksbank?» se responde
  con el calendario oficial (riksbank.se, HTML público sin clave, una
  página por año «calendar-AAAA»): el día 1 es la reunión («Monetary
  policy meeting: Decision...») y el día 2 la publicación de la
  decisión («Publication of monetary policy decision...»), que marca si
  hay Monetary Policy Report o Monetary Policy Update. Cada reunión se
  empareja con la PRIMERA publicación posterior a su fecha; una reunión
  sin publicación posterior es formato cambiado -> ``None``.
- Índice agregado: «¿qué bancos centrales se reúnen esta semana?» consulta
  EN PARALELO los calendarios oficiales ya cubiertos (BCE, BoE, BoJ, RBA,
  SNB, Norges Bank, Riksbank, Copom) y lista las decisiones del periodo
  pedido (hoy, esta semana, la próxima semana, este mes). Un banco que no
  responde se DECLARA («no responde ahora mismo»), nunca se omite en
  silencio; un banco sin reunión en el periodo se declara aparte; Fed y
  LPR de China quedan fuera y se dice. Todos caídos o periodo sin
  resolver -> ``None``.
- Reuniones del Copom (Banco Central de Brasil): «¿cuándo se reúne el
  Copom?» se responde con el calendario oficial (bcb.gov.br, feed ICS
  público sin clave «Reuniões do Copom»): un VEVENT por DÍA de reunión;
  cada reunión son dos días consecutivos y la decisión de la Selic se
  anuncia el segundo. Un grupo de días que no sea exactamente 2 es
  formato cambiado -> ``None``.
- Evaluaciones del SNB: «¿cuándo se reúne el Banco Nacional Suizo?» se
  responde con la agenda oficial de eventos (snb.ch, HTML público sin
  clave): las evaluaciones trimestrales con su hora (comunicado 9:30,
  hora de Suiza); la entrada «news conference» de la misma fecha no
  cuenta como segunda reunión.
- Publicación del LPR (PBoC): no existe calendario adelantado publicado;
  la regla oficial (página del LPR de chinamoney.com.cn) es «el día 20
  de cada mes a las 9:00 (hora de China), aplazado si es festivo». La
  respuesta ancla la ÚLTIMA fijación real del JSON oficial y deriva la
  siguiente fecha de la regla, diciendo que es una derivación y que un
  festivo en China puede moverla; nunca se presenta como calendario
  oficial adelantado.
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

import httpx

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
    r"(?i)\bbajar[áa]n?\b|\bsubir[áa]n?\b|\brecortar[áa]n?\b|\bmantendr[áa]n?\b|\bhar[áa]\s+la\s+fed\b"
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
_EFFECT_RE = re.compile(
    r"(?i)\befectos?\b|\bimpactos?\b|\bafecta(?:r[íi]a|n)?\b|\bconsecuencias?\b"
    r"|\bimplicaciones\b|\beffects?\b|\bimpacts?\b|\baffects?\b"
)

#: BCE nombrado: habilita la rama del calendario oficial del Consejo de
#: Gobierno (los temas europeos sin banco nombrado, o el euríbor, siguen
#: fuera de esta herramienta).
_ECB_BANK_RE = re.compile(r"(?i)\b(?:bce|ecb|banco\s+central\s+europeo|european\s+central\s+bank)\b")
_EURIBOR_RE = re.compile(r"(?i)\beur[íi]bor\b")

#: Calendario oficial del Consejo de Gobierno del BCE: página pública en
#: HTML (sin clave), pares <dt>dd/mm/yyyy</dt><dd>descripción</dd>.
_ECB_CAL_URL = "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html"
_ECB_CAL_NAME = "BCE, calendario oficial del Consejo de Gobierno"
_ECB_CAL_NAME_EN = "ECB, official Governing Council calendar"
_ECB_ITEM_RE = re.compile(r"<dt>\s*(\d{2}/\d{2}/\d{4})\s*</dt>\s*<dd>\s*(.*?)</dd>", re.S)
_MAX_ECB_MEETINGS = 2

#: Banco de Inglaterra: página pública de fechas del MPC (sin clave),
#: secciones «<año> confirmed dates» con filas «<día de semana> 17
#: December»; el año viene de la cabecera de la sección.
_BOE_BANK_RE = re.compile(r"(?i)\b(?:banco\s+de\s+inglaterra|bank\s+of\s+england|\bboe\b|\bmpc\b)\b")
_BOE_CAL_URL = "https://www.bankofengland.co.uk/monetary-policy/upcoming-mpc-dates"
_BOE_CAL_NAME = "Banco de Inglaterra, fechas oficiales del MPC"
_BOE_CAL_NAME_EN = "Bank of England, official MPC dates"
_BOE_SECTION_RE = re.compile(r"(20\d\d) confirmed dates")
_BOE_ROW_RE = re.compile(r"<td>\s*(?:\w+\s+)?(\d{1,2})\s+([A-Z][a-z]+)\s*</td>\s*<td>(.*?)</td>", re.S)
_BOE_MONTHS_EN = {
    name: i + 1
    for i, name in enumerate(
        (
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
    )
}
_MAX_BOE_MEETINGS = 2

#: Banco de Japón: página pública de reuniones de política monetaria
#: (sin clave), una tabla por año («<h2 id="p2027">2027</h2>») cuya
#: primera celda es «Jan. 21 (Thurs.), 22 (Fri.)» (reuniones de dos
#: días) y cuya celda «Outlook Report» solo lleva enlace cuando publican
#: el informe trimestral de perspectivas.
_BOJ_BANK_RE = re.compile(r"(?i)\b(?:banco\s+de\s+jap[oó]n|bank\s+of\s+japan|\bboj\b)\b")
_BOJ_CAL_URL = "https://www.boj.or.jp/en/mopo/mpmsche_minu/index.htm"
_BOJ_CAL_NAME = "Banco de Japón, calendario oficial de reuniones de política monetaria"
_BOJ_CAL_NAME_EN = "Bank of Japan, official monetary policy meeting schedule"
_BOJ_SECTION_RE = re.compile(r'<h2 id="p(20\d\d)">\1</h2>')
# El BoJ abrevia «Jan.»/«Feb.» pero escribe «June», «July» y «Sept.»:
# mes de 3-4 letras con punto opcional; la clave son sus 3 primeras.
_BOJ_ROW_RE = re.compile(
    r"<tr>\s*<td>\s*(?:<a\s[^>]*>)?\s*([A-Z][a-z]{2,4})\.??\s+(\d{1,2})\s+\(\w+\.\)"
    r"(?:\s*,?\s*(?:([A-Z][a-z]{2,4})\.??\s+)?(\d{1,2})\s+\(\w+\.\))?"
    r".*?</td>\s*<td>(.*?)</td>",
    re.S,
)
_BOJ_MONTHS_EN = {name[:3].lower(): month for name, month in _BOE_MONTHS_EN.items()}
_MAX_BOJ_MEETINGS = 2

#: RBA: página pública de calendarios de los consejos (sin clave), una
#: tabla por año («<caption>Board meeting schedule 2027</caption>») con
#: filas «<th scope="row">February</th><td>8&ndash;9 February</td>»; la
#: primera celda con fecha es la reunión del Monetary Policy Board (la
#: segunda es el Payments System Board, que no es decisión de tipos).
_RBA_BANK_RE = re.compile(
    r"(?i)\b(?:rba\b|reserve\s+bank\s+of\s+australia|banco\s+de\s+la\s+reserva\s+de\s+australia|"
    r"banco\s+central\s+(?:de\s+)?australiano)\b"
)
_RBA_CAL_URL = "https://www.rba.gov.au/schedules-events/board-meeting-schedules.html"
_RBA_CAL_NAME = "RBA, calendario oficial del Monetary Policy Board"
_RBA_CAL_NAME_EN = "RBA, official Monetary Policy Board schedule"
_RBA_SECTION_RE = re.compile(r"<caption[^>]*>\s*Board meeting schedule (20\d\d)\s*</caption>")
_RBA_ROW_RE = re.compile(r'<th scope="row">[A-Z][a-z]+</th>\s*<td>([^<]*)</td>')
_RBA_DATES_RE = re.compile(r"(\d{1,2})(?:\s+([A-Z][a-z]+))?\s*[\u2013-]\s*(\d{1,2})\s+([A-Z][a-z]+)")
_MAX_RBA_MEETINGS = 2

#: PBoC / LPR: sin calendario adelantado; regla oficial en la página del
#: LPR (chinamoney.com.cn): «el día 20 de cada mes, a las 9:00 (hora de
#: China); si es festivo, se aplaza al siguiente día hábil». El mismo
#: JSON oficial del histórico (sin clave) ancla la última fijación real.
_PBOC_BANK_RE = re.compile(
    r"(?i)\b(?:lpr\b|pboc\b|banco\s+(?:popular|del\s+pueblo)\s+(?:de\s+)?china|"
    r"banco\s+central\s+chin[ao]|people'?s\s+bank\s+of\s+china)\b"
)
_PBOC_LPR_JSON = "https://www.chinamoney.com.cn/ags/ms/cm-u-bk-currency/LprHis"
_PBOC_LPR_PAGE = "https://www.chinamoney.com.cn/chinese/bklpr/"
_PBOC_CAL_NAME = "Centro Nacional de Financiación Interbancaria de China, LPR"
_PBOC_CAL_NAME_EN = "National Interbank Funding Center of China, LPR"

#: SNB: agenda oficial de eventos (HTML público, sin clave): entradas
#: «<span class="publication-date">18.03.2027</span> … <h3>Monetary
#: policy assessment of 18 March 2027 (press release)</h3>». La decisión
#: va en el comunicado («press release»); la «news conference» del mismo
#: día es el mismo evento y se filtra.
_SNB_BANK_RE = re.compile(
    r"(?i)\b(?:snb\b|swiss\s+national\s+bank|banco\s+nacional\s+suizo|banco\s+central\s+suizo)\b"
)
_SNB_CAL_URL = "https://www.snb.ch/en/services-events/digital-services/event-schedule"
_SNB_CAL_NAME = "Banco Nacional Suizo, agenda oficial de evaluaciones de política monetaria"
_SNB_CAL_NAME_EN = "Swiss National Bank, official monetary policy assessment schedule"
# Cada entrada es un <li>: fecha, hora y título se leen DENTRO del mismo
# (un «.*?» que cruce al siguiente <li> emparejaría la fecha de un evento
# con el título de otro).
_SNB_LI_RE = re.compile(r'<li class="col-12 link-list-item">(.*?)</li>', re.S)
_SNB_DATE_RE = re.compile(r'<span class="publication-date[^"]*">\s*(\d{2})\.(\d{2})\.(\d{4})\s*</span>')
_SNB_TIME_RE = re.compile(r'<span class="publication-type[^"]*">\s*(\d{2}:\d{2})\s*</span>')
_SNB_TITLE_RE = re.compile(r"<h3[^>]*>\s*(Monetary policy assessment of [^<]*?)\s*</h3>")
_MAX_SNB_MEETINGS = 2

#: Norges Bank: calendario oficial con tag «Policy rate decisions»
#: (HTML público, sin clave): cada evento es un bloque
#: «<div class="news-hit news-hit--calendar-event">» con enlace
#: policy-rate-decisions/, título (con «and Monetary Policy Report» en
#: las trimestrales) y <time dateTime="2027-01-21T10:00:00+01:00">.
_NB_BANK_RE = re.compile(r"(?i)\b(?:norges\s+bank|banco\s+de\s+noruega|banco\s+central\s+noruego)\b")
_NB_CAL_URL = "https://www.norges-bank.no/en/news-events/calendar/?tags=Policy+rate+decisions"
_NB_CAL_NAME = "Norges Bank, calendario oficial de decisiones de tipos"
_NB_CAL_NAME_EN = "Norges Bank, official policy rate decision calendar"
_NB_BLOCK_RE = re.compile(
    r'<div class="news-hit news-hit--calendar-event">(.*?)(?=<div class="news-hit|\Z)', re.S
)
_NB_TITLE_RE = re.compile(r'href="/en/news-events/calendar/policy-rate-decisions/[^"]*"[^>]*>([^<]+)</a>')
_NB_DT_RE = re.compile(r'dateTime="(\d{4})-(\d{2})-(\d{2})T(\d{2}:\d{2})')
_MAX_NB_MEETINGS = 2
_RB_BANK_RE = re.compile(r"(?i)\b(?:riksbank|banco\s+de\s+suecia|banco\s+central\s+sueco)\b")
_RB_CAL_URL = "https://www.riksbank.se/en-gb/press-and-published/calendar/calendar-{year}/"
_RB_CAL_NAME = "Riksbank, calendario oficial de decisiones de tipos"
_RB_CAL_NAME_EN = "Riksbank, official policy rate decision calendar"
_RB_EVENT_RE = re.compile(r'<li class="event js-event[^>]*>(.*?)</li>', re.S)
_RB_DAY_RE = re.compile(
    r'<span class="day">\s*(\d{1,2})\s*</span>\s*<span class="month-year">\s*([A-Za-z]+)\.?\s+(\d{4})\s*</span>'
)
_RB_NAME_RE = re.compile(
    r'class="name js-ga-tracking-calendar-event-click-name"[^>]*>\s*(.*?)\s*<span class="icon', re.S
)
_RB_TIME_RE = re.compile(r'<span class="time">\s*<span>[A-Za-z]{3}\s+(\d{2}:\d{2})</span>')
_RB_MEETING_NAME = "Monetary policy meeting: Decision on monetary policy including the policy rate"
_RB_PUB_PREFIX = "Publication of monetary policy decision, including the policy rate"
_RB_MONTHS = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "sept": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}
_MAX_RB_MEETINGS = 3
_BCB_BANK_RE = re.compile(
    r"(?i)\b(?:copom|banco\s+central\s+(?:de\s+|do\s+)?brasil|banco\s+central\s+brasile[ñn]o|bcb)\b"
)
_BCB_CAL_URL = "https://www.bcb.gov.br/api/exportarics/sitebcb/agendaics?lista=Reuni%C3%B5es+do+Copom"
_BCB_CAL_NAME = "Banco Central de Brasil, calendario oficial de reuniones del Copom"
_BCB_CAL_NAME_EN = "Central Bank of Brazil, official Copom meeting calendar"
_BCB_EVENT_RE = re.compile(r"BEGIN:VEVENT(.*?)END:VEVENT", re.S)
_BCB_DTSTART_RE = re.compile(r"DTSTART[^:\r\n]*:(\d{8})")
_BCB_SUMMARY_RE = re.compile(r"SUMMARY:([^\r\n]+)")
_BCB_MEETING_SUMMARY = "Reunião do Copom"
_MAX_BCB_MEETINGS = 3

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


def _kinds_for(text: str) -> list[str]:
    """Todos los tipos pedidos en la pregunta, en orden de solape.

    Una pregunta con dos temas («el informe de empleo y la reunión de la
    Fed») se responde por ambos; omitir uno sin decirlo sería mentir.
    Cada tipo CONSUME su texto al casar: «JOLTS de ofertas de empleo» es
    un solo tema (JOLTS), no JOLTS + empleo, porque «ofertas de empleo»
    es su propio nombre y se retira antes de probar el tipo general.
    """
    kinds: list[str] = []
    consumed: list[tuple[int, int]] = []
    for kind, pattern in _KIND_RES:
        matches = [
            match
            for match in pattern.finditer(text)
            if not any(start < match.end() and match.start() < end for start, end in consumed)
        ]
        if matches:
            kinds.append(kind)
            consumed.extend(match.span() for match in matches)
    return kinds


def _kind_block(
    kind: str, kind_source: dict | None, events: list[dict], payload: dict, en: bool
) -> list[str]:
    """Sección de un tipo: sus próximas fechas o la ausencia honesta."""
    if events:
        if en:
            header = f"Next official {_RELEASE_EN[kind]} dates:"
        else:
            header = f"Próximas fechas oficiales de {_RELEASE_ES[kind]}:"
        return [header, *(_event_line(event, en) for event in events)]
    partial = kind_source is not None and kind_source.get("status") == "partial"
    covered = kind_source.get("covered_until") if kind_source is not None else None
    if partial and covered and en:
        return [
            f"No {_RELEASE_EN[kind]} appears in the covered stretch of the official "
            f"calendar, which only goes as far as {readable_date(covered, 'en')}; "
            "beyond that date it cannot be ruled out that one exists."
        ]
    if partial and covered:
        return [
            f"No consta ninguna publicación de {_RELEASE_ES[kind]} en el tramo "
            f"cubierto del calendario oficial, que llega hasta el "
            f"{readable_date(covered)}; más allá de esa fecha "
            "no se puede descartar que haya una."
        ]
    if en:
        return [
            f"There are no scheduled releases for {_RELEASE_EN[kind]} between "
            f"{readable_date(payload.get('from'), 'en')} and "
            f"{readable_date(payload.get('to'), 'en')} in the official calendar."
        ]
    return [
        f"No hay publicaciones programadas de {_RELEASE_ES[kind]} "
        f"entre el {readable_date(payload.get('from'))} y el "
        f"{readable_date(payload.get('to'))} en el calendario oficial."
    ]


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


async def _fetch_ecb_calendar() -> list[tuple[date, str]] | None:
    """Pares (fecha, descripción) de reuniones de política monetaria del BCE."""
    try:
        async with httpx.AsyncClient(
            timeout=_CALENDAR_TIMEOUT_SECONDS,
            headers={"User-Agent": "GerarAI-brain/1.0", "Accept": "text/html"},
        ) as client:
            response = await asyncio.wait_for(client.get(_ECB_CAL_URL), timeout=_CALENDAR_TIMEOUT_SECONDS)
            response.raise_for_status()
            return _parse_ecb_calendar(response.text)
    except Exception:  # noqa: BLE001 - una fuente caída no rompe el chat
        logger.warning("macro calendar: BCE no responde", exc_info=True)
        return None


def _parse_ecb_calendar(html: str) -> list[tuple[date, str]] | None:
    """Reuniones de política monetaria del HTML oficial; None si formato roto."""
    items: list[tuple[date, str]] = []
    for day_str, desc_html in _ECB_ITEM_RE.findall(html):
        desc = re.sub(r"<[^>]+>", "", desc_html).strip()
        if "monetary policy meeting" not in desc or "non-monetary" in desc:
            # «non-monetary policy meeting» contiene la subcadena buscada:
            # no es una reunión de decisión de tipos y no se presenta como tal.
            continue
        try:
            day, month, year = (int(piece) for piece in day_str.split("/"))
            items.append((date(year, month, day), desc))
        except ValueError:
            continue
    if not items:
        # La página oficial siempre lista reuniones futuras: cero filas es
        # cambio de formato, no ausencia de reuniones. Fail-closed.
        return None
    return items


def _next_ecb_meetings(items: list[tuple[date, str]], today: date) -> list[tuple[date, date]]:
    """Próximas reuniones (inicio, fin): Day 1 + Day 2 se presentan juntos."""
    upcoming = [(day, desc) for day, desc in items if day >= today]
    meetings: list[tuple[date, date]] = []
    i = 0
    while i < len(upcoming) and len(meetings) < _MAX_ECB_MEETINGS:
        day, desc = upcoming[i]
        if "(Day 1)" in desc and i + 1 < len(upcoming) and "(Day 2)" in upcoming[i + 1][1]:
            meetings.append((day, upcoming[i + 1][0]))
            i += 2
        else:
            meetings.append((day, day))
            i += 1
    return meetings


async def _answer_ecb_calendar(en: bool) -> ChatResponse | None:
    """Próximas reuniones de política monetaria del BCE, o None fail-closed."""
    items = await _fetch_ecb_calendar()
    meetings = _next_ecb_meetings(items or [], datetime.now(UTC).date())
    if not meetings:
        sink = LIVE_FAILURES.get()
        if sink is not None:
            sink.append(
                "the official ECB Governing Council calendar"
                if en
                else "el calendario oficial del Consejo de Gobierno del BCE"
            )
        return None
    if en:
        parts = ["Next ECB monetary policy meetings (official calendar):"]
    else:
        parts = ["Próximas reuniones de política monetaria del BCE (calendario oficial):"]
    for start, end in meetings:
        if start == end:
            when = readable_date(start, "en") if en else readable_date(start)
        elif en:
            when = f"{readable_date(start, 'en')} and {readable_date(end, 'en')}"
        else:
            when = f"{readable_date(start)} y {readable_date(end)}"
        if en:
            parts.append(
                f"- {when}: monetary policy meeting; the decision and press conference are on the second day."
                if start != end
                else f"- {when}: monetary policy meeting."
            )
        else:
            parts.append(
                f"- {when}: reunión de política monetaria; la decisión y la rueda "
                "de prensa son el segundo día."
                if start != end
                else f"- {when}: reunión de política monetaria."
            )
    parts.append(
        "Official calendar queried right now." if en else "Calendario oficial consultado ahora mismo."
    )
    return ChatResponse(
        answer="\n".join(parts),
        sources=[
            {
                "type": "macro_calendar",
                "id": "macro_calendar:ecb-gc",
                "title": _ECB_CAL_NAME_EN if en else _ECB_CAL_NAME,
                "url": _ECB_CAL_URL,
            }
        ],
        model="deterministic",
        prompt_version="brain-macro-calendar-v1",
        confidence=0.9,
        llm_trace={"path": "macro_calendar_live", "provider_calls": 0, "generated": False},
    )


async def _fetch_boe_calendar() -> list[tuple[date, bool]] | None:
    """Fechas del MPC del BoE; True si publican también el informe trimestral."""
    try:
        async with httpx.AsyncClient(
            timeout=_CALENDAR_TIMEOUT_SECONDS,
            headers={"User-Agent": "GerarAI-brain/1.0", "Accept": "text/html"},
        ) as client:
            response = await asyncio.wait_for(client.get(_BOE_CAL_URL), timeout=_CALENDAR_TIMEOUT_SECONDS)
            response.raise_for_status()
            return _parse_boe_calendar(response.text)
    except Exception:  # noqa: BLE001 - una fuente caída no rompe el chat
        logger.warning("macro calendar: BoE no responde", exc_info=True)
        return None


def _parse_boe_calendar(html: str) -> list[tuple[date, bool]] | None:
    """Filas de las secciones «<año> confirmed dates»; None si formato roto."""
    items: list[tuple[date, bool]] = []
    sections = _BOE_SECTION_RE.split(html.replace("&nbsp;", " "))
    # [preámbulo, año1, sección1, año2, sección2, ...]
    for year_str, section in zip(sections[1::2], sections[2::2], strict=True):
        for day_str, month_name, desc_html in _BOE_ROW_RE.findall(section):
            month = _BOE_MONTHS_EN.get(month_name)
            if month is None:
                continue
            desc = re.sub(r"<[^>]+>", "", desc_html)
            try:
                items.append((date(int(year_str), month, int(day_str)), "Monetary Policy Report" in desc))
            except ValueError:
                continue
    if not items:
        # La página oficial siempre lista fechas: cero filas es cambio de
        # formato, no ausencia de reuniones. Fail-closed.
        return None
    return items


async def _answer_boe_calendar(en: bool) -> ChatResponse | None:
    """Próximas reuniones del MPC del BoE, o None fail-closed."""
    items = await _fetch_boe_calendar()
    upcoming = [(day, report) for day, report in (items or []) if day >= datetime.now(UTC).date()]
    upcoming = upcoming[:_MAX_BOE_MEETINGS]
    if not upcoming:
        sink = LIVE_FAILURES.get()
        if sink is not None:
            sink.append(
                "the official Bank of England MPC calendar"
                if en
                else "el calendario oficial del MPC del Banco de Inglaterra"
            )
        return None
    if en:
        parts = ["Next Bank of England monetary policy (MPC) dates (official calendar):"]
    else:
        parts = ["Próximas reuniones de política monetaria del Banco de Inglaterra (calendario oficial):"]
    for day, report in upcoming:
        when = readable_date(day, "en") if en else readable_date(day)
        if en:
            parts.append(
                f"- {when}: MPC announcement of Bank Rate (with the quarterly Monetary Policy Report)."
                if report
                else f"- {when}: MPC announcement of Bank Rate."
            )
        else:
            parts.append(
                f"- {when}: anuncio del MPC de la Bank Rate (con el informe trimestral "
                "de política monetaria)."
                if report
                else f"- {when}: anuncio del MPC de la Bank Rate."
            )
    parts.append(
        "Official calendar queried right now." if en else "Calendario oficial consultado ahora mismo."
    )
    return ChatResponse(
        answer="\n".join(parts),
        sources=[
            {
                "type": "macro_calendar",
                "id": "macro_calendar:boe-mpc",
                "title": _BOE_CAL_NAME_EN if en else _BOE_CAL_NAME,
                "url": _BOE_CAL_URL,
            }
        ],
        model="deterministic",
        prompt_version="brain-macro-calendar-v1",
        confidence=0.9,
        llm_trace={"path": "macro_calendar_live", "provider_calls": 0, "generated": False},
    )


async def _fetch_boj_calendar() -> list[tuple[date, date, bool]] | None:
    """Reuniones (inicio, fin, con Outlook Report) del BoJ."""
    try:
        async with httpx.AsyncClient(
            timeout=_CALENDAR_TIMEOUT_SECONDS,
            headers={"User-Agent": "GerarAI-brain/1.0", "Accept": "text/html"},
        ) as client:
            response = await asyncio.wait_for(client.get(_BOJ_CAL_URL), timeout=_CALENDAR_TIMEOUT_SECONDS)
            response.raise_for_status()
            return _parse_boj_calendar(response.text)
    except Exception:  # noqa: BLE001 - una fuente caída no rompe el chat
        logger.warning("macro calendar: BoJ no responde", exc_info=True)
        return None


def _parse_boj_calendar(html: str) -> list[tuple[date, date, bool]] | None:
    """Filas de las tablas por año; None si formato roto."""
    items: list[tuple[date, date, bool]] = []
    sections = _BOJ_SECTION_RE.split(html)
    # [preámbulo, año1, sección1, año2, sección2, ...]
    for year_str, section in zip(sections[1::2], sections[2::2], strict=True):
        for month1, day1, month2, day2, outlook_html in _BOJ_ROW_RE.findall(section):
            start_month = _BOJ_MONTHS_EN.get(month1.lower()[:3])
            if start_month is None:
                continue
            end_month = _BOJ_MONTHS_EN.get(month2.lower()[:3]) if month2 else start_month
            if end_month is None:
                continue
            year = int(year_str)
            # Una reunión que cruza de diciembre a enero termina al año siguiente.
            end_year = year + 1 if end_month < start_month else year
            try:
                start = date(year, start_month, int(day1))
                end = date(end_year, end_month, int(day2)) if day2 else start
            except ValueError:
                continue
            # La celda «Outlook Report» es «-» salvo en los meses con
            # informe trimestral (las fechas futuras aún no tienen enlace).
            outlook = re.sub(r"<[^>]+>", "", outlook_html).strip() not in ("-", "")
            items.append((start, end, outlook))
    if not items:
        # La página oficial siempre lista reuniones futuras: cero filas es
        # cambio de formato, no ausencia de reuniones. Fail-closed.
        return None
    return items


async def _answer_boj_calendar(en: bool) -> ChatResponse | None:
    """Próximas reuniones de política monetaria del BoJ, o None fail-closed."""
    items = await _fetch_boj_calendar()
    today = datetime.now(UTC).date()
    # Una reunión en curso (hoy entre inicio y fin) sigue siendo «la próxima».
    upcoming = [meeting for meeting in (items or []) if meeting[1] >= today][:_MAX_BOJ_MEETINGS]
    if not upcoming:
        sink = LIVE_FAILURES.get()
        if sink is not None:
            sink.append(
                "the official Bank of Japan meeting schedule"
                if en
                else "el calendario oficial del Banco de Japón"
            )
        return None
    if en:
        parts = ["Next Bank of Japan monetary policy meetings (official calendar):"]
    else:
        parts = ["Próximas reuniones de política monetaria del Banco de Japón (calendario oficial):"]
    for start, end, outlook in upcoming:
        if start == end:
            when = readable_date(start, "en") if en else readable_date(start)
        elif en:
            when = f"{readable_date(start, 'en')} and {readable_date(end, 'en')}"
        else:
            when = f"{readable_date(start)} y {readable_date(end)}"
        if en:
            parts.append(
                f"- {when}: monetary policy meeting (with the quarterly Outlook Report)."
                if outlook
                else f"- {when}: monetary policy meeting."
            )
        else:
            parts.append(
                f"- {when}: reunión de política monetaria (con el informe trimestral "
                "de perspectivas, el Outlook Report)."
                if outlook
                else f"- {when}: reunión de política monetaria."
            )
    parts.append(
        "Official calendar queried right now." if en else "Calendario oficial consultado ahora mismo."
    )
    return ChatResponse(
        answer="\n".join(parts),
        sources=[
            {
                "type": "macro_calendar",
                "id": "macro_calendar:boj-mpm",
                "title": _BOJ_CAL_NAME_EN if en else _BOJ_CAL_NAME,
                "url": _BOJ_CAL_URL,
            }
        ],
        model="deterministic",
        prompt_version="brain-macro-calendar-v1",
        confidence=0.9,
        llm_trace={"path": "macro_calendar_live", "provider_calls": 0, "generated": False},
    )


async def _fetch_rba_calendar() -> list[tuple[date, date]] | None:
    """Reuniones (inicio, fin) del Monetary Policy Board del RBA."""
    try:
        async with httpx.AsyncClient(
            timeout=_CALENDAR_TIMEOUT_SECONDS,
            headers={"User-Agent": "GerarAI-brain/1.0", "Accept": "text/html"},
        ) as client:
            response = await asyncio.wait_for(client.get(_RBA_CAL_URL), timeout=_CALENDAR_TIMEOUT_SECONDS)
            response.raise_for_status()
            return _parse_rba_calendar(response.text)
    except Exception:  # noqa: BLE001 - una fuente caída no rompe el chat
        logger.warning("macro calendar: RBA no responde", exc_info=True)
        return None


def _parse_rba_calendar(html: str) -> list[tuple[date, date]] | None:
    """Filas del Monetary Policy Board por año; None si formato roto."""
    items: list[tuple[date, date]] = []
    sections = _RBA_SECTION_RE.split(html.replace("&ndash;", "\u2013"))
    # [preámbulo, año1, sección1, año2, sección2, ...]
    for year_str, section in zip(sections[1::2], sections[2::2], strict=True):
        for cell in _RBA_ROW_RE.findall(section):
            match = _RBA_DATES_RE.search(cell)
            if match is None:
                # Celda vacía (mes sin reunión) o formato nuevo: se salta.
                continue
            day1, month1, day2, month2 = match.groups()
            # Mismo mes si la celda no lo repite («2-3 February»); cruzado
            # si lo hace («31 July-1 August»).
            start_month = _BOE_MONTHS_EN.get(month1) if month1 else _BOE_MONTHS_EN.get(month2)
            end_month = _BOE_MONTHS_EN.get(month2)
            if start_month is None or end_month is None:
                continue
            year = int(year_str)
            end_year = year + 1 if end_month < start_month else year
            try:
                items.append((date(year, start_month, int(day1)), date(end_year, end_month, int(day2))))
            except ValueError:
                continue
    if not items:
        # La página oficial siempre lista reuniones futuras: cero filas es
        # cambio de formato, no ausencia de reuniones. Fail-closed.
        return None
    return items


async def _answer_rba_calendar(en: bool) -> ChatResponse | None:
    """Próximas reuniones del Monetary Policy Board del RBA, o None fail-closed."""
    items = await _fetch_rba_calendar()
    today = datetime.now(UTC).date()
    # Una reunión en curso (hoy entre inicio y fin) sigue siendo «la próxima».
    upcoming = [meeting for meeting in (items or []) if meeting[1] >= today][:_MAX_RBA_MEETINGS]
    if not upcoming:
        sink = LIVE_FAILURES.get()
        if sink is not None:
            sink.append(
                "the official RBA Monetary Policy Board schedule"
                if en
                else "el calendario oficial del Monetary Policy Board del RBA"
            )
        return None
    if en:
        parts = ["Next RBA Monetary Policy Board meetings (official calendar):"]
    else:
        parts = ["Próximas reuniones de política monetaria del RBA (calendario oficial):"]
    for start, end in upcoming:
        if start == end:
            when = readable_date(start, "en") if en else readable_date(start)
        elif en:
            when = f"{readable_date(start, 'en')} and {readable_date(end, 'en')}"
        else:
            when = f"{readable_date(start)} y {readable_date(end)}"
        if en:
            parts.append(
                f"- {when}: monetary policy meeting; the cash rate decision comes on the second day."
            )
        else:
            parts.append(
                f"- {when}: reunión de política monetaria; la decisión de la cash rate "
                "se anuncia el segundo día."
            )
    parts.append(
        "Official calendar queried right now." if en else "Calendario oficial consultado ahora mismo."
    )
    return ChatResponse(
        answer="\n".join(parts),
        sources=[
            {
                "type": "macro_calendar",
                "id": "macro_calendar:rba-mpb",
                "title": _RBA_CAL_NAME_EN if en else _RBA_CAL_NAME,
                "url": _RBA_CAL_URL,
            }
        ],
        model="deterministic",
        prompt_version="brain-macro-calendar-v1",
        confidence=0.9,
        llm_trace={"path": "macro_calendar_live", "provider_calls": 0, "generated": False},
    )


async def _fetch_pboc_lpr_last() -> tuple[date, str, str] | None:
    """Última fijación real del LPR: (fecha, 1 año, 5 años); None si caída."""
    try:
        async with httpx.AsyncClient(
            timeout=_CALENDAR_TIMEOUT_SECONDS,
            headers={"User-Agent": "GerarAI-brain/1.0", "Accept": "application/json"},
        ) as client:
            response = await asyncio.wait_for(client.get(_PBOC_LPR_JSON), timeout=_CALENDAR_TIMEOUT_SECONDS)
            response.raise_for_status()
            return _parse_pboc_lpr_last(response.json())
    except Exception:  # noqa: BLE001 - una fuente caída no rompe el chat
        logger.warning("macro calendar: LPR del PBoC no responde", exc_info=True)
        return None


def _parse_pboc_lpr_last(payload: dict) -> tuple[date, str, str] | None:
    """Primera fila del histórico oficial; None si formato roto."""
    records = payload.get("records") if isinstance(payload, dict) else None
    if not records:
        return None
    first = records[0]
    try:
        year, month, day = (int(piece) for piece in str(first["showDateCN"]).split("-"))
        return date(year, month, day), str(first["1Y"]), str(first["5Y"])
    except (KeyError, TypeError, ValueError):
        return None


def _next_lpr_candidate(today: date) -> tuple[date, bool]:
    """Siguiente día 20 posterior a hoy, rodado de fin de semana a lunes.

    Devuelve (fecha, rodada_por_fin_de_semana). Los festivos chinos no se
    pueden derivar: la respuesta lo declara junto a la fecha.
    """
    candidate = date(today.year, today.month, 20)
    if candidate <= today:
        month = today.month % 12 + 1
        year = today.year + (1 if today.month == 12 else 0)
        candidate = date(year, month, 20)
    rolled = candidate.weekday() >= 5
    while candidate.weekday() >= 5:  # sábado/domingo -> lunes
        candidate = date.fromordinal(candidate.toordinal() + 1)
    return candidate, rolled


async def _answer_pboc_lpr_calendar(en: bool) -> ChatResponse | None:
    """Regla oficial de publicación del LPR + última fijación real, o None."""
    last = await _fetch_pboc_lpr_last()
    if last is None:
        sink = LIVE_FAILURES.get()
        if sink is not None:
            sink.append(
                "the official LPR history (National Interbank Funding Center of China)"
                if en
                else "el histórico oficial del LPR (Centro Nacional de Financiación Interbancaria de China)"
            )
        return None
    last_date, lpr_1y, lpr_5y = last
    candidate, rolled = _next_lpr_candidate(datetime.now(UTC).date())
    if en:
        when_last = readable_date(last_date, "en")
        when_next = readable_date(candidate, "en")
        parts = [
            "The LPR is published on the 20th of each month at 9:00 (China time); if that day "
            "is a holiday it is postponed to the next business day (official rule of the "
            "National Interbank Funding Center).",
            f"- Latest fixing: {when_last} (1-year {lpr_1y}%, 5-year {lpr_5y}%).",
            f"- Following the rule, the next publication would be {when_next}"
            + (" (the 20th falls on a weekend)" if rolled else "")
            + "; a public holiday in China could move it. There is no published forward calendar.",
        ]
    else:
        when_last = readable_date(last_date)
        when_next = readable_date(candidate)
        parts = [
            "El LPR se publica el día 20 de cada mes a las 9:00 (hora de China); si es festivo, "
            "se aplaza al siguiente día hábil (regla oficial del Centro Nacional de "
            "Financiación Interbancaria).",
            f"- Última fijación: {when_last} (1 año {lpr_1y.replace('.', ',')}%, 5 años {lpr_5y.replace('.', ',')}%).",
            f"- Siguiendo la regla, la próxima publicación sería el {when_next}"
            + (" (el día 20 cae en fin de semana)" if rolled else "")
            + "; un festivo en China podría aplazarla. No hay calendario adelantado publicado.",
        ]
    return ChatResponse(
        answer="\n".join(parts),
        sources=[
            {
                "type": "macro_calendar",
                "id": "macro_calendar:pboc-lpr",
                "title": _PBOC_CAL_NAME_EN if en else _PBOC_CAL_NAME,
                "url": _PBOC_LPR_PAGE,
            }
        ],
        model="deterministic",
        prompt_version="brain-macro-calendar-v1",
        confidence=0.9,
        llm_trace={"path": "macro_calendar_live", "provider_calls": 0, "generated": False},
    )


async def _fetch_snb_calendar() -> list[tuple[date, str]] | None:
    """Evaluaciones (fecha, hora del comunicado) del SNB."""
    try:
        async with httpx.AsyncClient(
            timeout=_CALENDAR_TIMEOUT_SECONDS,
            headers={"User-Agent": "GerarAI-brain/1.0", "Accept": "text/html"},
        ) as client:
            response = await asyncio.wait_for(client.get(_SNB_CAL_URL), timeout=_CALENDAR_TIMEOUT_SECONDS)
            response.raise_for_status()
            return _parse_snb_calendar(response.text)
    except Exception:  # noqa: BLE001 - una fuente caída no rompe el chat
        logger.warning("macro calendar: SNB no responde", exc_info=True)
        return None


def _parse_snb_calendar(html: str) -> list[tuple[date, str]] | None:
    """Entradas «press release» de la agenda oficial; None si formato roto."""
    items: list[tuple[date, str]] = []
    for block in _SNB_LI_RE.findall(html):
        date_match = _SNB_DATE_RE.search(block)
        title_match = _SNB_TITLE_RE.search(block)
        if date_match is None or title_match is None:
            continue
        # La «news conference» de la misma fecha es el mismo evento.
        if "(press release)" not in title_match.group(1):
            continue
        time_match = _SNB_TIME_RE.search(block)
        day, month, year = date_match.groups()
        try:
            day_date = date(int(year), int(month), int(day))
        except ValueError:
            continue
        items.append((day_date, time_match.group(1) if time_match else ""))
    if not items:
        # La agenda oficial siempre lista evaluaciones futuras: cero filas
        # es cambio de formato, no ausencia de reuniones. Fail-closed.
        return None
    return items


async def _answer_snb_calendar(en: bool) -> ChatResponse | None:
    """Próximas evaluaciones de política monetaria del SNB, o None fail-closed."""
    items = await _fetch_snb_calendar()
    upcoming = [(day, hm) for day, hm in (items or []) if day >= datetime.now(UTC).date()]
    upcoming = upcoming[:_MAX_SNB_MEETINGS]
    if not upcoming:
        sink = LIVE_FAILURES.get()
        if sink is not None:
            sink.append(
                "the official SNB event schedule"
                if en
                else "la agenda oficial de eventos del Banco Nacional Suizo"
            )
        return None
    if en:
        parts = ["Next SNB monetary policy assessments (official schedule):"]
    else:
        parts = ["Próximas evaluaciones de política monetaria del Banco Nacional Suizo (calendario oficial):"]
    for day, time_hm in upcoming:
        when = readable_date(day, "en") if en else readable_date(day)
        # La hora se cita solo si la agenda la publica; nunca se inventa.
        hhmm = time_hm.lstrip("0")
        if en:
            parts.append(
                f"- {when}: monetary policy assessment and policy decision"
                + (f" (press release at {hhmm}, Switzerland time)." if hhmm else ".")
            )
        else:
            parts.append(
                f"- {when}: evaluación de política monetaria y decisión de tipos"
                + (f" (comunicado a las {hhmm}, hora de Suiza)." if hhmm else ".")
            )
    parts.append(
        "Official calendar queried right now." if en else "Calendario oficial consultado ahora mismo."
    )
    return ChatResponse(
        answer="\n".join(parts),
        sources=[
            {
                "type": "macro_calendar",
                "id": "macro_calendar:snb-assessment",
                "title": _SNB_CAL_NAME_EN if en else _SNB_CAL_NAME,
                "url": _SNB_CAL_URL,
            }
        ],
        model="deterministic",
        prompt_version="brain-macro-calendar-v1",
        confidence=0.9,
        llm_trace={"path": "macro_calendar_live", "provider_calls": 0, "generated": False},
    )


async def _fetch_nb_calendar() -> list[tuple[date, str, bool]] | None:
    """Decisiones (fecha, hora, con Monetary Policy Report) del Norges Bank."""
    try:
        async with httpx.AsyncClient(
            timeout=_CALENDAR_TIMEOUT_SECONDS,
            headers={"User-Agent": "GerarAI-brain/1.0", "Accept": "text/html"},
        ) as client:
            response = await asyncio.wait_for(client.get(_NB_CAL_URL), timeout=_CALENDAR_TIMEOUT_SECONDS)
            response.raise_for_status()
            return _parse_nb_calendar(response.text)
    except Exception:  # noqa: BLE001 - una fuente caída no rompe el chat
        logger.warning("macro calendar: Norges Bank no responde", exc_info=True)
        return None


def _parse_nb_calendar(html: str) -> list[tuple[date, str, bool]] | None:
    """Eventos «policy rate decision» por bloque; None si formato roto."""
    items: list[tuple[date, str, bool]] = []
    for block in _NB_BLOCK_RE.findall(html):
        title_match = _NB_TITLE_RE.search(block)
        dt_match = _NB_DT_RE.search(block)
        # Otros eventos (discursos, informes) comparten el bloque visual:
        # sin enlace policy-rate-decisions no son decisión de tipos.
        if title_match is None or dt_match is None:
            continue
        year, month, day, time_hm = dt_match.groups()
        try:
            day_date = date(int(year), int(month), int(day))
        except ValueError:
            continue
        items.append((day_date, time_hm, "Monetary Policy Report" in title_match.group(1)))
    if not items:
        # El calendario oficial siempre lista decisiones futuras: cero
        # filas es cambio de formato, no ausencia. Fail-closed.
        return None
    return items


async def _answer_nb_calendar(en: bool) -> ChatResponse | None:
    """Próximas decisiones de tipos del Norges Bank, o None fail-closed."""
    items = await _fetch_nb_calendar()
    upcoming = [m for m in (items or []) if m[0] >= datetime.now(UTC).date()][:_MAX_NB_MEETINGS]
    if not upcoming:
        sink = LIVE_FAILURES.get()
        if sink is not None:
            sink.append(
                "the official Norges Bank policy rate calendar"
                if en
                else "el calendario oficial de decisiones de tipos del Norges Bank"
            )
        return None
    if en:
        parts = ["Next Norges Bank policy rate decisions (official calendar):"]
    else:
        parts = ["Próximas decisiones de tipos del Norges Bank (calendario oficial):"]
    for day, time_hm, report in upcoming:
        when = readable_date(day, "en") if en else readable_date(day)
        # La hora se cita solo si el calendario la publica (viene en el dateTime).
        hhmm = time_hm.lstrip("0")
        if en:
            line = f"- {when}: policy rate decision"
            if report:
                line += " with the Monetary Policy Report"
            parts.append(line + (f" (announced at {hhmm}, Norway time)." if hhmm else "."))
        else:
            line = f"- {when}: decisión de tipos"
            if report:
                line += " con el informe de política monetaria"
            parts.append(line + (f" (anuncio a las {hhmm}, hora de Noruega)." if hhmm else "."))
    parts.append(
        "Official calendar queried right now." if en else "Calendario oficial consultado ahora mismo."
    )
    return ChatResponse(
        answer="\n".join(parts),
        sources=[
            {
                "type": "macro_calendar",
                "id": "macro_calendar:norges-rate",
                "title": _NB_CAL_NAME_EN if en else _NB_CAL_NAME,
                "url": _NB_CAL_URL,
            }
        ],
        model="deterministic",
        prompt_version="brain-macro-calendar-v1",
        confidence=0.9,
        llm_trace={"path": "macro_calendar_live", "provider_calls": 0, "generated": False},
    )


async def _fetch_rb_calendar() -> list[tuple[date, date, str | None, bool]] | None:
    """(reunión, publicación, hora publicación, con MPR) del Riksbank."""
    year = datetime.now(UTC).date().year
    try:
        async with httpx.AsyncClient(
            timeout=_CALENDAR_TIMEOUT_SECONDS,
            headers={"User-Agent": "GerarAI-brain/1.0", "Accept": "text/html"},
        ) as client:
            events: list[tuple[date, str, str | None]] = []
            for offset in (0, 1):
                response = await asyncio.wait_for(
                    client.get(_RB_CAL_URL.format(year=year + offset)),
                    timeout=_CALENDAR_TIMEOUT_SECONDS,
                )
                if response.status_code == 404 and offset == 1:
                    # La página del año siguiente aún no existe: las
                    # reuniones futuras del año en curso bastan.
                    continue
                response.raise_for_status()
                events.extend(_parse_rb_events(response.text))
            return _pair_rb_meetings(events)
    except Exception:  # noqa: BLE001 - una fuente caída no rompe el chat
        logger.warning("macro calendar: Riksbank no responde", exc_info=True)
        return None


def _parse_rb_events(html: str) -> list[tuple[date, str, str | None]]:
    """Eventos (fecha, nombre, hora) del calendario anual del Riksbank."""
    events: list[tuple[date, str, str | None]] = []
    for block in _RB_EVENT_RE.findall(html):
        day_match = _RB_DAY_RE.search(block)
        name_match = _RB_NAME_RE.search(block)
        if day_match is None or name_match is None:
            continue
        day_s, month_s, year_s = day_match.groups()
        month = _RB_MONTHS.get(month_s.lower())
        if month is None:
            continue
        name = re.sub(r"\s+", " ", name_match.group(1)).strip()
        time_match = _RB_TIME_RE.search(block)
        try:
            day_date = date(int(year_s), month, int(day_s))
        except ValueError:
            continue
        events.append((day_date, name, time_match.group(1) if time_match else None))
    return events


def _pair_rb_meetings(
    events: list[tuple[date, str, str | None]],
) -> list[tuple[date, date, str | None, bool]] | None:
    """Cada reunión con la PRIMERA publicación posterior; None si formato roto."""
    meetings = [e for e in events if e[1] == _RB_MEETING_NAME]
    publications = [e for e in events if e[1].startswith(_RB_PUB_PREFIX)]
    if not meetings:
        # El calendario oficial siempre lista reuniones: cero es cambio
        # de formato, no ausencia. Fail-closed.
        return None
    pairs: list[tuple[date, date, str | None, bool]] = []
    for meeting_date, _, _ in meetings:
        later = [p for p in publications if p[0] > meeting_date]
        if not later:
            # Una reunión sin su publicación es estructura cambiada:
            # responder a medias omitiría información sin avisar.
            return None
        pub_date, pub_name, pub_time = min(later, key=lambda p: p[0])
        if "Monetary Policy Report" in pub_name:
            report = True
        elif "Monetary Policy Update" in pub_name:
            report = False
        else:
            return None
        pairs.append((meeting_date, pub_date, pub_time, report))
    return sorted(pairs)


async def _answer_rb_calendar(en: bool) -> ChatResponse | None:
    """Próximas decisiones de tipos del Riksbank, o None fail-closed."""
    items = await _fetch_rb_calendar()
    today = datetime.now(UTC).date()
    # Una reunión celebrada ayer cuya decisión se publica mañana sigue
    # siendo «la próxima»: el filtro es por fecha de PUBLICACIÓN.
    upcoming = [m for m in (items or []) if m[1] >= today][:_MAX_RB_MEETINGS]
    if not upcoming:
        sink = LIVE_FAILURES.get()
        if sink is not None:
            sink.append(
                "the official Riksbank policy rate calendar"
                if en
                else "el calendario oficial de decisiones de tipos del Riksbank"
            )
        return None
    if en:
        parts = ["Next Riksbank policy rate decisions (official calendar):"]
    else:
        parts = ["Próximas decisiones de tipos del Riksbank (calendario oficial):"]
    for meeting, publication, time_hm, report in upcoming:
        meeting_s = readable_date(meeting, "en") if en else readable_date(meeting)
        pub_s = readable_date(publication, "en") if en else readable_date(publication)
        doc = "Monetary Policy Report" if report else "Monetary Policy Update"
        if en:
            line = (
                f"- {meeting_s}: monetary policy meeting; the decision is published on {pub_s} with the {doc}"
            )
            line += f" (at {time_hm}, Sweden time)." if time_hm else "."
        else:
            line = (
                f"- {meeting_s}: reunión de política monetaria; la decisión se publica "
                f"el {pub_s} con el {doc}"
            )
            line += f" (a las {time_hm}, hora de Suecia)." if time_hm else "."
        parts.append(line)
    parts.append(
        "Official calendar queried right now." if en else "Calendario oficial consultado ahora mismo."
    )
    return ChatResponse(
        answer="\n".join(parts),
        sources=[
            {
                "type": "macro_calendar",
                "id": "macro_calendar:riksbank-rate",
                "title": _RB_CAL_NAME_EN if en else _RB_CAL_NAME,
                "url": _RB_CAL_URL.format(year=today.year),
            }
        ],
        model="deterministic",
        prompt_version="brain-macro-calendar-v1",
        confidence=0.9,
        llm_trace={"path": "macro_calendar_live", "provider_calls": 0, "generated": False},
    )


async def _fetch_bcb_calendar() -> list[tuple[date, date]] | None:
    """Reuniones del Copom (inicio, decisión) desde el ICS oficial del BCB."""
    try:
        async with httpx.AsyncClient(
            timeout=_CALENDAR_TIMEOUT_SECONDS,
            headers={"User-Agent": "GerarAI-brain/1.0", "Accept": "text/calendar"},
        ) as client:
            response = await asyncio.wait_for(client.get(_BCB_CAL_URL), timeout=_CALENDAR_TIMEOUT_SECONDS)
            response.raise_for_status()
            return _parse_bcb_calendar(response.text)
    except Exception:  # noqa: BLE001 - una fuente caída no rompe el chat
        logger.warning("macro calendar: Banco Central de Brasil no responde", exc_info=True)
        return None


def _parse_bcb_calendar(ics: str) -> list[tuple[date, date]] | None:
    """Agrupa los días del ICS en reuniones de 2 días; None si formato roto."""
    days: set[date] = set()
    for block in _BCB_EVENT_RE.findall(ics):
        summary_match = _BCB_SUMMARY_RE.search(block)
        dt_match = _BCB_DTSTART_RE.search(block)
        # La fecha se lee del DTSTART del MISMO evento, nunca del DTSTAMP.
        if summary_match is None or dt_match is None:
            continue
        if summary_match.group(1).strip() != _BCB_MEETING_SUMMARY:
            continue
        raw = dt_match.group(1)
        try:
            days.add(date(int(raw[:4]), int(raw[4:6]), int(raw[6:8])))
        except ValueError:
            continue
    if not days:
        # El calendario oficial siempre lista reuniones: cero días es
        # cambio de formato, no ausencia. Fail-closed.
        return None
    ordered = sorted(days)
    meetings: list[list[date]] = []
    group = [ordered[0]]
    for day in ordered[1:]:
        if day.toordinal() == group[-1].toordinal() + 1:
            group.append(day)
        else:
            meetings.append(group)
            group = [day]
    meetings.append(group)
    pairs: list[tuple[date, date]] = []
    for g in meetings:
        if len(g) != 2:
            # Las reuniones del Copom son siempre de dos días: un grupo
            # distinto rompe el supuesto, y responder a medias mentiría.
            return None
        pairs.append((g[0], g[1]))
    return pairs


async def _answer_bcb_calendar(en: bool) -> ChatResponse | None:
    """Próximas reuniones del Copom, o None fail-closed."""
    items = await _fetch_bcb_calendar()
    today = datetime.now(UTC).date()
    # Una reunión empezada ayer que decide mañana sigue siendo «la
    # próxima»: el filtro es por fecha de DECISIÓN (segundo día).
    upcoming = [m for m in (items or []) if m[1] >= today][:_MAX_BCB_MEETINGS]
    if not upcoming:
        sink = LIVE_FAILURES.get()
        if sink is not None:
            sink.append(
                "the official Copom meeting calendar (Banco Central do Brasil)"
                if en
                else "el calendario oficial de reuniones del Copom (Banco Central de Brasil)"
            )
        return None
    if en:
        parts = ["Next Copom meetings (Central Bank of Brazil, official calendar):"]
    else:
        parts = ["Próximas reuniones del Copom (Banco Central de Brasil, calendario oficial):"]
    for start, decision in upcoming:
        start_s = readable_date(start, "en") if en else readable_date(start)
        decision_s = readable_date(decision, "en") if en else readable_date(decision)
        if en:
            parts.append(
                f"- {start_s} and {decision_s}: Copom meeting (the Selic decision is "
                "announced on the second day)."
            )
        else:
            parts.append(
                f"- {start_s} y {decision_s}: reunión del Copom (la decisión de la Selic "
                "se anuncia el segundo día)."
            )
    parts.append(
        "Official calendar queried right now." if en else "Calendario oficial consultado ahora mismo."
    )
    return ChatResponse(
        answer="\n".join(parts),
        sources=[
            {
                "type": "macro_calendar",
                "id": "macro_calendar:copom",
                "title": _BCB_CAL_NAME_EN if en else _BCB_CAL_NAME,
                "url": _BCB_CAL_URL,
            }
        ],
        model="deterministic",
        prompt_version="brain-macro-calendar-v1",
        confidence=0.9,
        llm_trace={"path": "macro_calendar_live", "provider_calls": 0, "generated": False},
    )


_AGG_BANKS_RE = re.compile(r"(?i)\b(?:bancos\s+centrales|central\s+banks)\b")
_AGG_VERB_RE = re.compile(
    r"(?i)\bre[úu]n(?:e|en|ir[áa]n?|iones?)\b|\bdecid(?:e|en|ir[áa]n?)\b|\bmeet(?:s|ing|ings)?\b"
    r"|\bdecisions?\b|\bdecisiones\b|\btipos\b|\brates?\b"
)
_AGG_TODAY_RE = re.compile(r"(?i)\bhoy\b|\btoday\b")
_AGG_WEEK_RE = re.compile(r"(?i)\besta\s+semana\b|\bthis\s+week\b")
_AGG_NEXT_WEEK_RE = re.compile(
    r"(?i)\b(?:la\s+)?(?:semana\s+que\s+viene|pr[oó]xima\s+semana)\b|\bnext\s+week\b"
)
_AGG_MONTH_RE = re.compile(r"(?i)\beste\s+mes\b|\bthis\s+month\b")

#: (nombre ES, nombre EN, función fetch, adaptador a (inicio, decisión), url)
#: La función se busca por nombre en CADA llamada (los tests la sustituyen).
_AGG_BANKS: tuple[tuple[str, str, str, str], ...] = (
    ("BCE", "ECB", "_fetch_ecb_calendar", _ECB_CAL_URL),
    ("Banco de Inglaterra", "Bank of England", "_fetch_boe_calendar", _BOE_CAL_URL),
    ("Banco de Japón", "Bank of Japan", "_fetch_boj_calendar", _BOJ_CAL_URL),
    ("RBA (Australia)", "RBA (Australia)", "_fetch_rba_calendar", _RBA_CAL_URL),
    ("Banco Nacional Suizo", "Swiss National Bank", "_fetch_snb_calendar", _SNB_CAL_URL),
    ("Norges Bank", "Norges Bank", "_fetch_nb_calendar", _NB_CAL_URL),
    ("Riksbank", "Riksbank", "_fetch_rb_calendar", _RB_CAL_URL.format(year="AAAA")),
    ("Copom (Brasil)", "Copom (Brazil)", "_fetch_bcb_calendar", _BCB_CAL_URL),
)


def _agg_pairs(fetch_name: str, items: list) -> list[tuple[date, date]]:
    """Reuniones como (inicio, decisión) según la forma de cada calendario."""
    if fetch_name == "_fetch_ecb_calendar":
        return _next_ecb_meetings(items, date.min)
    if fetch_name in ("_fetch_boe_calendar", "_fetch_snb_calendar", "_fetch_nb_calendar"):
        return [(i[0], i[0]) for i in items]
    # BoJ, RBA, Copom: (inicio, fin/decisión, ...); Riksbank: (reunión, publicación, ...)
    return [(i[0], i[1]) for i in items]


def _agg_range(text: str, today: date) -> tuple[date, date] | None:
    """Periodo pedido, o None si no se puede resolver (fail-closed)."""
    if _AGG_TODAY_RE.search(text):
        return today, today
    if _AGG_NEXT_WEEK_RE.search(text):
        monday = date.fromordinal(today.toordinal() - today.weekday() + 7)
        return monday, date.fromordinal(monday.toordinal() + 6)
    if _AGG_WEEK_RE.search(text):
        return today, date.fromordinal(today.toordinal() + (6 - today.weekday()))
    if _AGG_MONTH_RE.search(text):
        first_next = date(today.year + (today.month == 12), today.month % 12 + 1, 1)
        return today, date.fromordinal(first_next.toordinal() - 1)
    return None


async def _answer_central_banks_overview(text: str) -> ChatResponse | None:
    """«¿Qué bancos centrales se reúnen esta semana?» con los calendarios oficiales."""
    if (
        _AGG_VERB_RE.search(text) is None
        or _CONCEPT_RE.search(text)
        or _PREDICTION_RE.search(text)
        or _VALUE_RE.search(text)
        or _EURIBOR_RE.search(text)
        or _US_MACRO_RE.search(text)
    ):
        return None
    for bank_re in (
        _ECB_BANK_RE,
        _BOE_BANK_RE,
        _BOJ_BANK_RE,
        _RBA_BANK_RE,
        _PBOC_BANK_RE,
        _SNB_BANK_RE,
        _NB_BANK_RE,
        _RB_BANK_RE,
        _BCB_BANK_RE,
    ):
        if bank_re.search(text):
            # Mixta con un banco concreto: no se responde una parte.
            return None
    en = _english()
    today = datetime.now(UTC).date()
    window = _agg_range(text, today)
    if window is None:
        return None
    start_w, end_w = window
    results = await asyncio.gather(*(globals()[b[2]]() for b in _AGG_BANKS))
    rows: list[tuple[date, str]] = []
    quiet: list[str] = []
    failed: list[str] = []
    sources: list[dict] = []
    for (name_es, name_en, fetch_name, url), items in zip(_AGG_BANKS, results, strict=True):
        name = name_en if en else name_es
        if items is None:
            failed.append(name)
            continue
        sources.append(
            {
                "type": "macro_calendar",
                "id": f"macro_calendar:overview:{fetch_name.removeprefix('_fetch_').removesuffix('_calendar')}",
                "title": name,
                "url": url.replace("AAAA", str(today.year)),
            }
        )
        hits = [(s, d) for s, d in _agg_pairs(fetch_name, items) if d >= start_w and s <= end_w]
        if not hits:
            quiet.append(name)
        for _, decision in hits:
            rows.append((decision, name))
    if not sources:
        sink = LIVE_FAILURES.get()
        if sink is not None:
            sink.append(
                "the official central bank calendars"
                if en
                else "los calendarios oficiales de bancos centrales"
            )
        return None
    rows.sort()
    fmt = (lambda d: readable_date(d, "en")) if en else readable_date
    span = fmt(start_w) if start_w == end_w else (f"{fmt(start_w)} - {fmt(end_w)}")
    if en:
        parts = [f"Central bank decisions, {span} (official calendars):"]
    else:
        parts = [f"Decisiones de bancos centrales, {span} (calendarios oficiales):"]
    if rows:
        parts.extend(f"- {fmt(d)}: {name}." for d, name in rows)
    else:
        parts.append(
            "- No scheduled decisions in this period."
            if en
            else "- Ninguna decisión prevista en este periodo."
        )
    if quiet:
        parts.append(
            ("No meeting in this period: " if en else "Sin reunión en este periodo: ")
            + ", ".join(quiet)
            + "."
        )
    if failed:
        parts.append(
            (
                "Not answering right now (their meetings are NOT included): "
                if en
                else "No responden ahora mismo (sus reuniones NO se incluyen): "
            )
            + ", ".join(failed)
            + "."
        )
    parts.append(
        "Not covered here: the Fed (ask about the U.S. calendar) and China's LPR."
        if en
        else "No cubre: la Reserva Federal (pregunta por el calendario de EE. UU.) ni el LPR de China."
    )
    return ChatResponse(
        answer="\n".join(parts),
        sources=sources,
        model="deterministic",
        prompt_version="brain-macro-calendar-v1",
        confidence=0.9,
        llm_trace={"path": "macro_calendar_live", "provider_calls": 0, "generated": False},
    )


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
    if _AGG_BANKS_RE.search(text):
        # «Qué bancos centrales...»: índice agregado; nunca cae al calendario de EE. UU.
        return await _answer_central_banks_overview(text)
    if not _RELEASE_INTENT_RE.search(text):
        return None
    ecb_asked = _ECB_BANK_RE.search(text) is not None
    boe_asked = _BOE_BANK_RE.search(text) is not None
    boj_asked = _BOJ_BANK_RE.search(text) is not None
    rba_asked = _RBA_BANK_RE.search(text) is not None
    pboc_asked = _PBOC_BANK_RE.search(text) is not None
    snb_asked = _SNB_BANK_RE.search(text) is not None
    nb_asked = _NB_BANK_RE.search(text) is not None
    rb_asked = _RB_BANK_RE.search(text) is not None
    bcb_asked = _BCB_BANK_RE.search(text) is not None
    if (
        not ecb_asked
        and not boe_asked
        and not boj_asked
        and not rba_asked
        and not pboc_asked
        and not snb_asked
        and not nb_asked
        and not rb_asked
        and not bcb_asked
        and not _US_MACRO_RE.search(text)
    ):
        return None
    if (
        _CONCEPT_RE.search(text)
        or _VALUE_RE.search(text)
        or _PREDICTION_RE.search(text)
        or _EARNINGS_RE.search(text)
        or _CORPORATE_RE.search(text)
        or _UNCOVERED_TOPIC_RE.search(text)
        or _EFFECT_RE.search(text)
        or (not ecb_asked and _EUROPE_RE.search(text))
    ):
        return None
    if (
        ecb_asked
        or boe_asked
        or boj_asked
        or rba_asked
        or pboc_asked
        or snb_asked
        or nb_asked
        or rb_asked
        or bcb_asked
    ):
        # Mixta con otro banco o de euríbor: no se responde una parte
        # sin decirlo; la ruta normal contesta después.
        banks = (
            ecb_asked,
            boe_asked,
            boj_asked,
            rba_asked,
            pboc_asked,
            snb_asked,
            nb_asked,
            rb_asked,
            bcb_asked,
        )
        if _US_MACRO_RE.search(text) or _EURIBOR_RE.search(text) or banks.count(True) > 1:
            return None
        if ecb_asked:
            return await _answer_ecb_calendar(_english())
        if boe_asked:
            return await _answer_boe_calendar(_english())
        if boj_asked:
            return await _answer_boj_calendar(_english())
        if rba_asked:
            return await _answer_rba_calendar(_english())
        if pboc_asked:
            return await _answer_pboc_lpr_calendar(_english())
        if snb_asked:
            return await _answer_snb_calendar(_english())
        if nb_asked:
            return await _answer_nb_calendar(_english())
        if rb_asked:
            return await _answer_rb_calendar(_english())
        return await _answer_bcb_calendar(_english())

    en = _english()
    kinds = _kinds_for(text)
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
    kind_sources = {kind: _source_for_kind(sources, kind) for kind in kinds}
    for kind in kinds:
        source = kind_sources[kind]
        if source is not None and source.get("status") == "unavailable":
            # La fuente oficial de uno de los tipos pedidos no respondió:
            # fail-closed. Responder a medias omitiría ese tema sin decirlo.
            sink = LIVE_FAILURES.get()
            if sink is not None:
                sink.append(
                    f"the official {source['name']} calendar"
                    if en
                    else f"el calendario oficial de {source['name']}"
                )
            return None

    parts: list[str] = []
    if kinds:
        for kind in kinds:
            events = [e for e in all_events if e.get("kind") == kind][:_MAX_EVENTS_KIND]
            parts.extend(_kind_block(kind, kind_sources[kind], events, payload, en))
    else:
        events = all_events[:_MAX_EVENTS_GENERIC]
        if events:
            parts.append(
                "Next official US macro calendar dates (FOMC and BLS):"
                if en
                else "Próximas fechas oficiales del calendario macro de EE. UU. (FOMC y BLS):"
            )
            parts.extend(_event_line(event, en) for event in events)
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
