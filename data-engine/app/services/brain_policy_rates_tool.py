"""Herramienta de tipos oficiales de bancos centrales del Cerebro, con cita.

Responde «¿a cuánto están los tipos de interés?», «¿cuál es el tipo del
BCE?», «what is the Fed rate?»... con el tipo oficial VIGENTE pedido EN
VIVO a la fuente, sin clave:

- BCE (Banco Central Europeo): tipo principal de financiación (MRR) y tipo
  de la facilidad de depósito (DFR), API SDMX del BCE (conector ecb_data).
- Fed (Reserva Federal): rango objetivo de los fondos federales y tipo
  efectivo (EFFR), API pública de la Fed de Nueva York.
- Banco de Inglaterra: Bank Rate oficial diario (CSV público, sin clave).
- Banco de Japón: tipo básico de descuento y préstamo oficial (Basic
  Discount Rate), CSV público del BoJ (sin clave).
- Banco de Canadá: tipo objetivo a un día (target overnight rate), API
  Valet pública (JSON, sin clave).
- Banco de la Reserva de Australia (RBA): cash rate objetivo, tabla
  pública A2 del propio banco (xlsx, sin clave).
- Banco Popular de China (PBoC): LPR (tipo de referencia de préstamos,
  1 y 5 años), API pública JSON de China Money (sin clave).

Composición DETERMINISTA (sin LLM): cada tipo con su fecha de vigencia y su
fuente; nunca una cifra sin fecha. Si una fuente no responde, se responde
con la otra y se declara la que falta (avisar en vez de ocultar); si
ninguna responde, fail-closed: ``None`` y la ruta normal sigue, con el
aviso de fallo en vivo (``LIVE_FAILURES``) cableado en
``chat_service.answer``.

NO es de esta herramienta: el tipo de cambio (ruta FX), la hipoteca o el
préstamo del usuario, la rentabilidad de un bono (mercado) ni el calendario
de reuniones y decisiones (ruta de calendario macro).
"""

from __future__ import annotations

import asyncio
import io
import logging
import re
from datetime import date, datetime, timedelta

import httpx
import openpyxl

from app.core.i18n import current_language_is_english as _english
from app.schemas import ChatResponse
from app.services.brain_live_tools import LIVE_FAILURES, _live_calls_allowed
from app.services.connectors.ecb_data import EcbDataClient

logger = logging.getLogger(__name__)

_TIMEOUT_SECONDS = 8.0

#: Claves SDW del BCE: nivel vigente del tipo principal (MRR) y de la
#: facilidad de depósito (DFR), flujo FM (tipos del mercado monetario).
_ECB_MRR_KEY = "B.U2.EUR.4F.KR.MRR_FR.LEV"
_ECB_DFR_KEY = "B.U2.EUR.4F.KR.DFR.LEV"
_ECB_URL = (
    "https://www.ecb.europa.eu/stats/policy_and_exchange_rates/key_ecb_interest_rates/html/index.en.html"
)
_ECB_NAME = "BCE (Banco Central Europeo), tipos oficiales"
_ECB_NAME_EN = "ECB (European Central Bank), official key rates"

#: Banco de Inglaterra: Bank Rate diario (IUDBEDR), CSV público sin clave.
#: El endpoint exige Datefrom/Dateto explícitos; sin ellos responde un
#: «Object moved» a la página de error (verificado en vivo 2026-12-10).
_BOE_URL = "https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp"
_BOE_PAGE = "https://www.bankofengland.co.uk/boeapps/database/Bank-Rate.asp"
_BOE_NAME = "Banco de Inglaterra, Bank Rate oficial"
_BOE_NAME_EN = "Bank of England, official Bank Rate"

#: Banco de Japón: CSV público del tipo básico de descuento y préstamo
#: (Basic Discount Rate), codificado en CP932, una fila por cambio.
_BOJ_URL = "https://www.boj.or.jp/en/statistics/boj/other/discount/cdab0101.csv"
_BOJ_PAGE = "https://www.boj.or.jp/en/statistics/boj/other/discount/index.htm"
_BOJ_NAME = "Banco de Japón, tipo básico de descuento oficial"
_BOJ_NAME_EN = "Bank of Japan, official Basic Discount Rate"

#: Una fila de dato del CSV del BoJ: «2026.09.24,1.5».
_BOJ_ROW_RE = re.compile(r"^\d{4}\.\d{2}\.\d{2},")

#: Banco de Canadá: API Valet (JSON, sin clave), serie V39079 «Target for
#: the overnight rate» (tipo oficial, diaria laborable), la más reciente
#: primero con recent=5.
_BOC_URL = "https://www.bankofcanada.ca/valet/observations/V39079/json?recent=5"
_BOC_PAGE = "https://www.bankofcanada.ca/rates/interest-rates/canadian-interest-rates/"
_BOC_NAME = "Banco de Canadá, tipo objetivo a un día oficial"
_BOC_NAME_EN = "Bank of Canada, official target overnight rate"
_BOC_SERIES = "V39079"

#: Banco de la Reserva de Australia (RBA): tabla pública A2 «Changes in
#: Monetary Policy», una fila por cambio del cash rate objetivo. La fecha
#: es la del anuncio; según la nota del propio banco, el tipo rige desde
#: el día siguiente.
_RBA_URL = "https://www.rba.gov.au/statistics/tables/xls/a02hist.xlsx"
_RBA_PAGE = "https://www.rba.gov.au/statistics/cash-rate/"
_RBA_NAME = "Banco de la Reserva de Australia, cash rate objetivo oficial"
_RBA_NAME_EN = "Reserve Bank of Australia, official cash rate target"

#: Banco Popular de China (PBoC): LPR (Loan Prime Rate, tipo de referencia
#: de los préstamos, fijación mensual), API pública JSON de China Money
#: (National Interbank Funding Center, publicador oficial del LPR). La
#: API exige startDate/endDate; se piden los últimos 45 días y las filas
#: vienen la más reciente primero.
_PBOC_URL = "https://www.chinamoney.com.cn/ags/ms/cm-u-bk-currency/LprHis"
_PBOC_PAGE = "https://www.chinamoney.com.cn/chinese/bklpr/"
_PBOC_NAME = "Banco Popular de China, LPR oficial (tipo de referencia de préstamos)"
_PBOC_NAME_EN = "People's Bank of China, official LPR (loan prime rate)"

#: API pública de la Fed de Nueva York: EFFR con el rango objetivo vigente.
_FED_URL = "https://markets.newyorkfed.org/api/rates/unsecured/effr/last/1.json"
_FED_PAGE = "https://www.newyorkfed.org/markets/reference-rates/effr"
_FED_NAME = "Reserva Federal (Fed de Nueva York), rango objetivo de los fondos federales"
_FED_NAME_EN = "Federal Reserve (New York Fed), federal funds target range"

#: Bancos reconocidos: patrón → clave. Sin banco nombrado se responden todos.
_BANKS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"(?i)\b(?:bce|ecb|banco\s+central\s+europeo|european\s+central\s+bank|"
            r"eurozona|euro\s*area|zona\s+(?:del\s+)?euro)\b"
        ),
        "ECB",
    ),
    (
        re.compile(
            r"(?i)\b(?:fed|reserva\s+federal|federal\s+reserve|fondos\s+federales|"
            r"federal\s+funds|ee\s?uu|usa|u\.?s\.?)\b"
        ),
        "FED",
    ),
    (
        re.compile(
            r"(?i)\b(?:banco\s+de\s+inglaterra|bank\s+of\s+england|\bboe\b|"
            r"reino\s+unido|united\s+kingdom|bank\s+rate)\b"
        ),
        "BOE",
    ),
    (
        re.compile(r"(?i)\b(?:banco\s+de\s+jap[oó]n|bank\s+of\s+japan|\bboj\b|jap[oó]n|japan)\b"),
        "BOJ",
    ),
    (
        re.compile(r"(?i)\b(?:banco\s+de\s+canad[aá]|bank\s+of\s+canada|\bboc\b|canad[aá]|canada)\b"),
        "BOC",
    ),
    (
        re.compile(
            r"(?i)\b(?:banco\s+(?:de\s+la\s+reserva\s+)?de\s+australia|"
            r"reserve\s+bank\s+of\s+australia|\brba\b|australia)\b"
        ),
        "RBA",
    ),
    (
        re.compile(
            r"(?i)\b(?:banco\s+(?:popular\s+)?de\s+china|people's\s+bank\s+of\s+china|"
            r"\bpboc\b|china|chino|chinese|\blpr\b)\b"
        ),
        "PBOC",
    ),
)

#: Intención de tipo oficial: «tipos de interés», «tipo del BCE»,
#: «interest rate», «policy rate», «bank rate».
_ASK_RE = re.compile(
    r"(?i)\b(?:tipos?\s+de\s+inter[eé]s|tipo\s+(?:oficial|de\s+pol[ií]tica\s+monetaria|rector)|"
    r"interest\s+rates?|policy\s+rates?|bank\s+rates?|key\s+rates?|"
    r"tipo\s+de\s+inter[eé]s)\b"
)

#: «tipo»/«rate» a secas junto a un banco nombrado también es la pregunta:
#: «¿cuál es el tipo del BCE?», «what is the Fed rate?».
_RATE_WORD_RE = re.compile(r"(?i)\b(?:tipos?|rates?)\b")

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

#: Bancos centrales que la gente nombra y esta herramienta AÚN no cubre:
#: se responden BCE y Fed y se declara la cobertura, nunca se hace pasar
#: el tipo de otro banco por el suyo.
_UNCOVERED_BANK_RE = re.compile(r"(?i)\b(?:banxico|banco\s+de\s+m[eé]xico)\b")

#: Lo que NO es el tipo oficial: cambio (ruta FX), producto del usuario
#: (hipoteca, préstamo, depósito contratado), mercado (rentabilidad de
#: bonos) o calendario de reuniones/decisiones (ruta macro).
_EXCLUDE_RE = re.compile(
    r"(?i)\b(?:cambio|exchange|divisa|currency|fx\b|"
    r"hipoteca\w*|mortgage|pr[eé]stamos?|loans?|cr[eé]dito|credit\s+card|"
    r"mi\s+(?:cuenta|dep[oó]sito)|rentabilidad|yield|bonos?|bonds?|"
    r"reuni[oó]n\w*|meeting|decisi[oó]n|decision|subir\w*|bajar\w*|raise|cut|hike)\b"
)


def _banks_in(text: str) -> list[str]:
    """Bancos nombrados en la pregunta, sin duplicados; vacío = todos."""
    out: list[str] = []
    for pattern, code in _BANKS:
        if pattern.search(text) and code not in out:
            out.append(code)
    return out


async def _fetch_ecb() -> list[tuple[str, str, float]] | None:
    """[(etiqueta, fecha, valor)] del BCE, o None si la fuente no responde."""
    try:
        client = EcbDataClient()

        async def _both() -> tuple:
            return (
                await client.last("FM", _ECB_MRR_KEY, n=1),
                await client.last("FM", _ECB_DFR_KEY, n=1),
            )

        mrr, dfr = await asyncio.wait_for(_both(), timeout=_TIMEOUT_SECONDS)
    except Exception:  # noqa: BLE001 - una fuente caída no rompe el chat
        logger.warning("policy rates tool: BCE no responde", exc_info=True)
        return None
    if not mrr or not dfr:
        return None
    return [
        ("MRR", mrr[-1].period, mrr[-1].value),
        ("DFR", dfr[-1].period, dfr[-1].value),
    ]


async def _fetch_fed() -> tuple[str, float, float, float] | None:
    """(fecha, desde, hasta, efectivo) de la Fed, o None si no responde."""
    try:
        async with httpx.AsyncClient(
            timeout=_TIMEOUT_SECONDS,
            headers={"User-Agent": "GerarAI-brain/1.0", "Accept": "application/json"},
        ) as client:
            response = await asyncio.wait_for(client.get(_FED_URL), timeout=_TIMEOUT_SECONDS)
            response.raise_for_status()
            rates = response.json().get("refRates") or []
    except Exception:  # noqa: BLE001 - una fuente caída no rompe el chat
        logger.warning("policy rates tool: Fed no responde", exc_info=True)
        return None
    if not rates:
        return None
    row = rates[0]
    try:
        return (
            str(row["effectiveDate"]),
            float(row["targetRateFrom"]),
            float(row["targetRateTo"]),
            float(row["percentRate"]),
        )
    except (KeyError, TypeError, ValueError):
        return None


def _fmt(value: float, english: bool) -> str:
    """Tipo con dos decimales, sin ceros de relleno a la derecha.

    En español el decimal va con coma («2,15%»); en inglés con punto.
    """
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return text if english else text.replace(".", ",")


async def _fetch_boe() -> tuple[str, float] | None:
    """(fecha, Bank Rate) del Banco de Inglaterra, o None si no responde."""
    today = date.today()
    params = {
        "csv.x": "yes",
        "Datefrom": (today - timedelta(days=10)).strftime("%d/%b/%Y"),
        "Dateto": today.strftime("%d/%b/%Y"),
        "SeriesCodes": "IUDBEDR",
        "UsingCodes": "Y",
        "VPD": "Y",
    }
    try:
        async with httpx.AsyncClient(
            timeout=_TIMEOUT_SECONDS,
            headers={"User-Agent": "GerarAI-brain/1.0", "Accept": "text/csv"},
        ) as client:
            response = await asyncio.wait_for(client.get(_BOE_URL, params=params), timeout=_TIMEOUT_SECONDS)
            response.raise_for_status()
            rows = [line for line in response.text.splitlines() if "," in line]
    except Exception:  # noqa: BLE001 - una fuente caída no rompe el chat
        logger.warning("policy rates tool: BoE no responde", exc_info=True)
        return None
    if not rows:
        return None
    last = rows[-1].rsplit(",", 1)
    try:
        return (rows[-1].split(",", 1)[0].strip(), float(last[1]))
    except (IndexError, ValueError):
        return None


async def _fetch_boj() -> tuple[str, float] | None:
    """(fecha ISO, Basic Discount Rate) del Banco de Japón, o None si no responde."""
    try:
        async with httpx.AsyncClient(
            timeout=_TIMEOUT_SECONDS,
            headers={"User-Agent": "GerarAI-brain/1.0", "Accept": "text/csv"},
        ) as client:
            response = await asyncio.wait_for(client.get(_BOJ_URL), timeout=_TIMEOUT_SECONDS)
            response.raise_for_status()
            rows = [line for line in response.content.decode("cp932").splitlines() if _BOJ_ROW_RE.match(line)]
    except Exception:  # noqa: BLE001 - una fuente caída no rompe el chat
        logger.warning("policy rates tool: BoJ no responde", exc_info=True)
        return None
    if not rows:
        return None
    day, rate = rows[-1].split(",", 1)
    try:
        return (day.replace(".", "-"), float(rate))
    except ValueError:
        return None


async def _fetch_boc() -> tuple[str, float] | None:
    """(fecha, tipo objetivo a un día) del Banco de Canadá, o None si no responde."""
    try:
        async with httpx.AsyncClient(
            timeout=_TIMEOUT_SECONDS,
            headers={"User-Agent": "GerarAI-brain/1.0", "Accept": "application/json"},
        ) as client:
            response = await asyncio.wait_for(client.get(_BOC_URL), timeout=_TIMEOUT_SECONDS)
            response.raise_for_status()
            observations = response.json().get("observations") or []
    except Exception:  # noqa: BLE001 - una fuente caída no rompe el chat
        logger.warning("policy rates tool: BoC no responde", exc_info=True)
        return None
    if not observations:
        return None
    latest = observations[0]
    try:
        return (str(latest["d"]), float(latest[_BOC_SERIES]["v"]))
    except (KeyError, TypeError, ValueError):
        return None


async def _fetch_rba() -> tuple[str, float] | None:
    """(fecha anuncio ISO, cash rate objetivo) del RBA, o None si no responde."""
    try:
        async with httpx.AsyncClient(
            timeout=_TIMEOUT_SECONDS,
            headers={"User-Agent": "GerarAI-brain/1.0"},
        ) as client:
            response = await asyncio.wait_for(client.get(_RBA_URL), timeout=_TIMEOUT_SECONDS)
            response.raise_for_status()
            payload = response.content
    except Exception:  # noqa: BLE001 - una fuente caída no rompe el chat
        logger.warning("policy rates tool: RBA no responde", exc_info=True)
        return None
    return await asyncio.to_thread(_parse_rba_xlsx, payload)


def _parse_rba_xlsx(payload: bytes) -> tuple[str, float] | None:
    """Última fila con fecha de la hoja «Data» del A2 del RBA."""
    try:
        book = openpyxl.load_workbook(io.BytesIO(payload), read_only=True)
        rows = [
            row
            for row in book["Data"].iter_rows(values_only=True)
            if row and isinstance(row[0], (date, datetime)) and len(row) > 2 and row[2] is not None
        ]
    except Exception:  # noqa: BLE001 - un xlsx corrupto o cambio de formato no rompe el chat
        logger.warning("policy rates tool: RBA xlsx ilegible", exc_info=True)
        return None
    if not rows:
        return None
    announced, _, target = rows[-1][:3]
    try:
        day = announced.date().isoformat() if isinstance(announced, datetime) else announced.isoformat()
        return (day, float(target))
    except (TypeError, ValueError, AttributeError):
        return None


async def _fetch_pboc() -> tuple[str, float, float] | None:
    """(fecha ISO, LPR 1 año, LPR 5 años) del PBoC, o None si no responde."""
    today = date.today()
    params = {
        "lang": "CN",
        "startDate": (today - timedelta(days=45)).isoformat(),
        "endDate": today.isoformat(),
    }
    try:
        async with httpx.AsyncClient(
            timeout=_TIMEOUT_SECONDS,
            headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
        ) as client:
            response = await asyncio.wait_for(client.get(_PBOC_URL, params=params), timeout=_TIMEOUT_SECONDS)
            response.raise_for_status()
            records = response.json().get("records") or []
    except Exception:  # noqa: BLE001 - una fuente caída no rompe el chat
        logger.warning("policy rates tool: PBoC no responde", exc_info=True)
        return None
    if not records:
        return None
    latest = records[0]
    try:
        return (str(latest["showDateCN"]), float(latest["1Y"]), float(latest["5Y"]))
    except (KeyError, TypeError, ValueError):
        return None


def answer_lines(
    bank: str,
    ecb: list[tuple[str, str, float]] | None,
    fed: tuple[str, float, float, float] | None,
    boe: tuple[str, float] | None = None,
    boj: tuple[str, float] | None = None,
    boc: tuple[str, float] | None = None,
    rba: tuple[str, float] | None = None,
    pboc: tuple[str, float, float] | None = None,
    *,
    english: bool,
) -> tuple[list[str], list[dict], list[str]]:
    """Líneas, citas y nombres de fuentes caídas para un banco."""
    lines: list[str] = []
    citations: list[dict] = []
    missing: list[str] = []
    if bank == "ECB":
        if ecb is None:
            missing.append("el BCE" if not english else "the ECB")
            return lines, citations, missing
        by_label = {label: (period, value) for label, period, value in ecb}
        mrr_period, mrr = by_label["MRR"]
        dfr_period, dfr = by_label["DFR"]
        if english:
            lines.append(
                f"**ECB**: main refinancing rate {_fmt(mrr, english)}% in force since {mrr_period}; "
                f"deposit facility {_fmt(dfr, english)}% since {dfr_period}."
            )
        else:
            lines.append(
                f"**BCE**: tipo principal de financiación {_fmt(mrr, english)}% vigente desde {mrr_period}; "
                f"facilidad de depósito {_fmt(dfr, english)}% desde {dfr_period}."
            )
        citations.append(
            {
                "type": "policy_rate",
                "id": "ecb:key-rates",
                "title": _ECB_NAME_EN if english else _ECB_NAME,
                "url": _ECB_URL,
            }
        )
        return lines, citations, missing
    if bank == "BOE":
        if boe is None:
            missing.append("el Banco de Inglaterra" if not english else "the Bank of England")
            return lines, citations, missing
        boe_date, boe_rate = boe
        if english:
            lines.append(f"**Bank of England**: Bank Rate {_fmt(boe_rate, english)}% as of {boe_date}.")
        else:
            lines.append(
                f"**Banco de Inglaterra**: Bank Rate oficial {_fmt(boe_rate, english)}% al {boe_date}."
            )
        citations.append(
            {
                "type": "policy_rate",
                "id": "boe:bank-rate",
                "title": _BOE_NAME_EN if english else _BOE_NAME,
                "url": _BOE_PAGE,
            }
        )
        return lines, citations, missing
    if bank == "BOJ":
        if boj is None:
            missing.append("el Banco de Japón" if not english else "the Bank of Japan")
            return lines, citations, missing
        boj_date, boj_rate = boj
        if english:
            lines.append(
                f"**Bank of Japan**: official Basic Discount Rate {_fmt(boj_rate, english)}% in force since {boj_date}."
            )
        else:
            lines.append(
                f"**Banco de Japón**: tipo básico de descuento oficial {_fmt(boj_rate, english)}% en vigor desde {boj_date}."
            )
        citations.append(
            {
                "type": "policy_rate",
                "id": "boj:discount-rate",
                "title": _BOJ_NAME_EN if english else _BOJ_NAME,
                "url": _BOJ_PAGE,
            }
        )
        return lines, citations, missing
    if bank == "BOC":
        if boc is None:
            missing.append("el Banco de Canadá" if not english else "the Bank of Canada")
            return lines, citations, missing
        boc_date, boc_rate = boc
        if english:
            lines.append(
                f"**Bank of Canada**: target overnight rate {_fmt(boc_rate, english)}% as of {boc_date}."
            )
        else:
            lines.append(
                f"**Banco de Canadá**: tipo objetivo a un día {_fmt(boc_rate, english)}% al {boc_date}."
            )
        citations.append(
            {
                "type": "policy_rate",
                "id": "boc:overnight-target",
                "title": _BOC_NAME_EN if english else _BOC_NAME,
                "url": _BOC_PAGE,
            }
        )
        return lines, citations, missing
    if bank == "RBA":
        if rba is None:
            missing.append(
                "el Banco de la Reserva de Australia" if not english else "the Reserve Bank of Australia"
            )
            return lines, citations, missing
        rba_date, rba_rate = rba
        if english:
            lines.append(
                f"**Reserve Bank of Australia**: cash rate target {_fmt(rba_rate, english)}% announced {rba_date}."
            )
        else:
            lines.append(
                f"**Banco de la Reserva de Australia**: cash rate objetivo {_fmt(rba_rate, english)}% anunciado el {rba_date}."
            )
        citations.append(
            {
                "type": "policy_rate",
                "id": "rba:cash-rate-target",
                "title": _RBA_NAME_EN if english else _RBA_NAME,
                "url": _RBA_PAGE,
            }
        )
        return lines, citations, missing
    if bank == "PBOC":
        if pboc is None:
            missing.append("el Banco Popular de China" if not english else "the People's Bank of China")
            return lines, citations, missing
        pboc_date, lpr_1y, lpr_5y = pboc
        if english:
            lines.append(
                f"**People's Bank of China**: loan prime rate (LPR) {_fmt(lpr_1y, english)}% 1-year and "
                f"{_fmt(lpr_5y, english)}% 5-year, fixing of {pboc_date}."
            )
        else:
            lines.append(
                f"**Banco Popular de China**: tipo de referencia de préstamos (LPR) {_fmt(lpr_1y, english)}% "
                f"a 1 año y {_fmt(lpr_5y, english)}% a 5 años, fijación del {pboc_date}."
            )
        citations.append(
            {
                "type": "policy_rate",
                "id": "pboc:lpr",
                "title": _PBOC_NAME_EN if english else _PBOC_NAME,
                "url": _PBOC_PAGE,
            }
        )
        return lines, citations, missing
    if fed is None:
        missing.append("la Fed" if not english else "the Fed")
        return lines, citations, missing
    date_str, low, high, eff = fed
    if english:
        lines.append(
            f"**Fed**: federal funds target range {_fmt(low, english)}-{_fmt(high, english)}%; "
            f"effective rate (EFFR) {_fmt(eff, english)}% on {date_str}."
        )
    else:
        lines.append(
            f"**Fed**: rango objetivo de los fondos federales {_fmt(low, english)}-{_fmt(high, english)}%; "
            f"tipo efectivo (EFFR) {_fmt(eff, english)}% el {date_str}."
        )
    citations.append(
        {
            "type": "policy_rate",
            "id": "fed:effr",
            "title": _FED_NAME_EN if english else _FED_NAME,
            "url": _FED_PAGE,
        }
    )
    return lines, citations, missing


async def answer_policy_rates_question(question: str) -> ChatResponse | None:
    """Tipos oficiales vigentes con fuente y fecha, o None si no procede.

    ``None`` significa «esta herramienta no se hace cargo»: la pregunta no
    es de tipos oficiales, es de cambio/producto/mercado/calendario, o
    ninguna fuente respondió; la ruta normal responde después.
    """
    text = (question or "").strip()
    if not text or _EXCLUDE_RE.search(text) or _CONCEPT_RE.search(text):
        return None
    banks = _banks_in(text)
    uncovered = _UNCOVERED_BANK_RE.search(text) if not banks else None
    # «tipo del BCE» / «the Fed rate» casan por banco nombrado + «tipo»/
    # «rate»; un banco aún no cubierto («tipos de Banxico») también.
    if not _ASK_RE.search(text) and not ((banks or uncovered) and _RATE_WORD_RE.search(text)):
        return None
    if not _live_calls_allowed():
        return None
    banks = banks or ["ECB", "FED", "BOE", "BOJ", "BOC", "RBA", "PBOC"]
    english = _english()

    ecb: list[tuple[str, str, float]] | None = None
    fed: tuple[str, float, float, float] | None = None
    boe: tuple[str, float] | None = None
    boj: tuple[str, float] | None = None
    boc: tuple[str, float] | None = None
    rba: tuple[str, float] | None = None
    pboc: tuple[str, float, float] | None = None
    if "ECB" in banks:
        ecb = await _fetch_ecb()
    if "FED" in banks:
        fed = await _fetch_fed()
    if "BOE" in banks:
        boe = await _fetch_boe()
    if "BOJ" in banks:
        boj = await _fetch_boj()
    if "BOC" in banks:
        boc = await _fetch_boc()
    if "RBA" in banks:
        rba = await _fetch_rba()
    if "PBOC" in banks:
        pboc = await _fetch_pboc()

    lines: list[str] = []
    citations: list[dict] = []
    missing: list[str] = []
    for bank in banks:
        bank_lines, bank_citations, bank_missing = answer_lines(
            bank, ecb, fed, boe, boj=boj, boc=boc, rba=rba, pboc=pboc, english=english
        )
        lines.extend(bank_lines)
        citations.extend(bank_citations)
        missing.extend(bank_missing)

    if not lines:
        sink = LIVE_FAILURES.get()
        if sink is not None:
            sink.append(
                "the official central bank rates"
                if english
                else "los tipos oficiales de los bancos centrales"
            )
        return None
    if uncovered is not None:
        if english:
            lines.append(
                f"I cover the ECB, the Fed, the Bank of England, the Bank of Japan, the Bank of Canada, the Reserve Bank of Australia and the People's Bank of China for now; {uncovered.group(0)} has no live source here yet."
            )
        else:
            lines.append(
                f"De momento cubro el BCE, la Fed, el Banco de Inglaterra, el Banco de Japón, el Banco de Canadá, el Banco de la Reserva de Australia y el Banco Popular de China; {uncovered.group(0)} aún no tiene fuente en vivo aquí."
            )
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
        prompt_version="brain-policy-rates-v1",
        confidence=0.9,
        llm_trace={"path": "policy_rates_live", "provider_calls": 0, "generated": False},
    )
