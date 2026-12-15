"""Guía de la empresa (previsiones declaradas) sacada de sus propios documentos.

Caso real (8-nov-2026): el desglose por partes de los expertos dejaba el
servicio móvil directo de ASTS «infravalorado por falta de estimaciones»
porque GerarAI no guardaba ninguna previsión, aunque la nota de resultados
del 10-ago-2026 (8-K, EX-99.2) dice: «On track to achieve full year 2026
revenue guidance of $150.0 million to $200.0 million».

Regla general (nunca por emisor, sin modelo, sin red): en el texto ya
ingerido de los documentos de la empresa (notas de resultados de los 8-K/6-K,
transcripciones, informes) se buscan frases con
- una palabra de previsión (guidance, outlook, expects, anticipates, targets,
  reaffirms, on track to…),
- una magnitud (revenue, net sales, adjusted EBITDA, EBITDA, operating
  income, free cash flow, capital expenditures, EPS),
- un rango (``$X to $Y``, ``between $X and $Y``) o una cifra única con
  «approximately/about/at least», con su escala (thousand/million/billion),
- y un periodo futuro o en curso (full year 2026, fiscal 2027, Q4 2026,
  second half of 2026) respecto a la fecha del documento.
v2 (frente E, universo SEC/ESEF amplio): el mismo contrato en los formatos
europeos de los filings ESEF/CNMV y de los emisores extranjeros 6-K/20-F:
moneda tras la cifra («entre 1.000 y 1.100 millones de euros», «450-480
millones de euros», «1.0 to 1.1 billion euros»), número español (miles con
punto, decimales con coma), magnitudes y periodos en español (ingresos,
ebitda ajustado, beneficio neto, segundo semestre de 2027, ejercicio 2027).
Sin escala declarada solo se acepta el beneficio por acción: una cifra suelta
sin escala ni moneda explícita nunca se convierte en guía.

Cada previsión se guarda en ``declared_input_values`` como dato OFICIAL
(``method='extract'``, ``status='oficial'``) con la frase literal, la URL y
la fecha del documento, clave ``guidance.<magnitud>.<periodo>``; la más
reciente gana. Sin las cuatro piezas no se guarda nada: nunca se adivina.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from itertools import islice
from typing import Any
from urllib.parse import urlsplit

EXTRACTOR_VERSION = "company_guidance v2"
MAX_DOCUMENTS = 30
MAX_AGE_DAYS = 400

_PRIMARY_GUIDANCE_TYPES = frozenset({
    "sec", "edgar", "sec_edgar", "sec_filing", "filing", "10-k", "10-q", "8-k", "6-k",
    "20-f", "cnmv", "esef", "esef_filing", "regulator", "exchange_filing", "ir",
    "company_ir", "investor_relations", "press_release", "earnings_release",
    "shareholder_letter", "primary_official", "earnings_call", "transcript",
})


_CUE = re.compile(
    r"\b(guidance|outlook|expects?|expected|expecting|anticipates?|anticipated|projects?|projected|forecasts?|"
    r"targets?|targeting|reaffirm(?:s|ed|ing)?|reiterat(?:es|ed|ing)|raises?|raised|on track to|"
    r"prev[eé]|previsi[oó]n|objetivo|espera(?:mos)?|prevemos|anticipa(?:mos)?|estima(?:mos)?|"
    r"reafirma(?:mos)?|mantiene|mantenemos|perspectivas|previsiones|gu[ií]a)\b",
    re.I,
)
# Magnitud -> sus formas en el texto (orden: la más específica primero).
METRICS: tuple[tuple[str, str], ...] = (
    ("adjusted_ebitda", r"adjusted\s+ebitda|ebitda\s+ajustado"),
    ("ebitda", r"ebitda"),
    ("free_cash_flow", r"free\s+cash\s+flow|flujo\s+de\s+caja\s+libre"),
    ("operating_income", r"operating\s+(?:income|profit)|beneficio\s+operativo|resultado\s+operativo|"
     r"resultado\s+de\s+explotaci[oó]n|ebit"),
    ("net_income", r"net\s+(?:income|profit)|beneficio\s+neto|resultado\s+neto"),
    ("capex", r"capital\s+expenditures?|capex|inversiones\s+de\s+capital|inversi[oó]n\s+en\s+inmovilizado"),
    ("adjusted_eps", r"beneficio\s+(?:neto\s+)?por\s+acci[oó]n\s+ajustado"),
    ("eps", r"(?:diluted\s+)?(?:earnings|eps)\s+per\s+(?:diluted\s+)?share|\beps\b|"
     r"beneficio\s+(?:neto\s+)?por\s+acci[oó]n|\bbpa\b"),
    ("revenue", r"(?:total\s+)?(?:net\s+)?revenues?|net\s+sales|total\s+sales|\bsales\b|"
     r"ingresos|ventas\s+netas|cifra\s+de\s+(?:negocios|ventas)|facturaci[oó]n"),
)
_METRIC_RE = [(key, re.compile(r"\b(?:" + pat + r")\b", re.I)) for key, pat in METRICS]
_CCY = r"(?P<ccy>US\$|C\$|CA\$|A\$|\$|€|£|USD\s?|CAD\s?|EUR\s?|GBP\s?|CHF\s?)"
_NUM = r"(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
_SCALE = r"(?:\s*(thousand|million|billion|mn|bn|m|b)\b)?"
_RANGE = re.compile(
    r"(?:between\s+)?" + _CCY + r"\s?" + _NUM + _SCALE + r"\s*(?:to|and|-|–|—)\s*(?:" + _CCY.replace("ccy", "ccy2")
    + r")?\s?" + _NUM + _SCALE,
    re.I,
)
_SINGLE = re.compile(
    r"\b(approximately|about|around|roughly|at least|of|exceed(?:ing)?|over)\s+" + _CCY + r"\s?" + _NUM + _SCALE,
    re.I,
)
# Formatos europeos (ESEF/CNMV, 6-K): la moneda va tras la cifra y la escala
# en palabras («millones de euros», «billion euros»); el número español usa
# punto de miles y coma decimal. La moneda explícita es obligatoria.
_EU_NUM = r"(\d{1,3}(?:[.,]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)"
_EU_SCALE = r"(mil\s+millones|miles\s+de\s+millones|millones|mill[oó]n|miles|billion|million|thousand|bn|mn)"
_EU_CCY = r"(euros?|d[oó]lares|dolares|libras|francos\s+suizos|EUR|USD|GBP|CHF|€|\$|£)"
_SUFFIX_RANGE = re.compile(
    r"(?:entre\s+)?" + _EU_NUM + r"(?:\s*" + _EU_SCALE + r")?\s*(?:to|and|a|y|-|–|—)\s*"
    + _EU_NUM + r"(?:\s*" + _EU_SCALE + r")?\s*(?:de\s+)?" + _EU_CCY + r"\b",
    re.I,
)
_SUFFIX_SINGLE = re.compile(
    r"\b(approximately|about|around|roughly|at least|of|exceed(?:ing)?|over|aproximadamente|"
    r"alrededor\s+de|en\s+torno\s+a|cerca\s+de|al\s+menos|m[aá]s\s+de|superior\s+a|de)\s+"
    + _EU_NUM + r"(?:\s*" + _EU_SCALE + r")?\s*(?:de\s+)?" + _EU_CCY + r"\b",
    re.I,
)
# «€1.000 a €1.100 millones»: moneda delante, número y escala españoles.
_ES_PREFIX_RANGE = re.compile(
    r"(?:entre\s+)?(€|EUR\s?|\$|USD\s?)" + _EU_NUM + r"(?:\s*" + _EU_SCALE + r")?\s*(?:a|y|-|–|—)\s*"
    r"(?:€|EUR\s?|\$|USD\s?)?" + _EU_NUM + r"\s*" + _EU_SCALE + r"\b",
    re.I,
)
_ES_SCALES = {"mil millones": Decimal(1_000_000_000), "miles de millones": Decimal(1_000_000_000),
              "millones": Decimal(1_000_000), "millón": Decimal(1_000_000), "millon": Decimal(1_000_000),
              "miles": Decimal(1_000)}
_EU_CURRENCIES = {"euro": "EUR", "euros": "EUR", "€": "EUR", "eur": "EUR",
                  "dólares": "USD", "dolares": "USD", "$": "USD", "usd": "USD",
                  "libras": "GBP", "£": "GBP", "gbp": "GBP",
                  "francos suizos": "CHF", "chf": "CHF"}


def _eu_amount(num: str, scale: str | None) -> Decimal:
    """Número europeo -> Decimal con su escala. La escala manda el idioma:
    «millones» = formato español (1.000 = mil, 2,5 = dos y medio);
    «million/billion» = formato inglés (1.000 = uno). Sin escala, la coma
    marca decimal español y el punto decimal inglés."""
    word = re.sub(r"\s+", " ", (scale or "").lower())
    if word in _ES_SCALES:
        if "," in num:
            head, _, tail = num.partition(",")
            value = Decimal(head.replace(".", "") + "." + tail)
        elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+", num):
            value = Decimal(num.replace(".", ""))
        else:
            value = Decimal(num)
        return value * _ES_SCALES[word]
    if word in _SCALES:
        return Decimal(num.replace(",", "")) * _SCALES[word]
    if "," in num and "." not in num:
        return Decimal(num.replace(",", "."))
    return Decimal(num.replace(",", ""))


_YEAR_PERIOD = re.compile(
    r"\b(?:(?P<half>first|second)\s+half\s+(?:of\s+)?(?:fiscal\s+(?:year\s+)?)?(?P<hy>20\d{2})"
    r"|(?P<q>first|second|third|fourth)\s+quarter\s+(?:of\s+)?(?:fiscal\s+(?:year\s+)?)?(?P<qy>20\d{2})"
    r"|q(?P<qn>[1-4])\s*(?:fy)?'?(?P<qny>20\d{2})"
    r"|(?:full[\s-]year|fiscal(?:\s+year)?|fy|year)\s*'?(?P<fy>20\d{2})"
    r"|(?P<fy2>20\d{2})\s+(?:full[\s-]year|fiscal\s+year|annual)"
    r"|(?P<half_es>primer|segundo)\s+semestre\s+(?:de\s+)?(?P<hy_es>20\d{2})"
    r"|(?P<q_es>primer|segundo|tercer|cuarto)\s+trimestre\s+(?:de\s+)?(?P<qy_es>20\d{2})"
    r"|(?:ejercicio(?:\s+fiscal)?|año(?:\s+fiscal)?)\s+(?:de\s+)?(?P<fy_es>20\d{2}))\b",
    re.I,
)
_QUARTERS = {"first": 1, "second": 2, "third": 3, "fourth": 4,
             "primer": 1, "segundo": 2, "tercer": 3, "cuarto": 4}
_SCALES = {"thousand": Decimal(1_000), "million": Decimal(1_000_000), "mn": Decimal(1_000_000),
           "m": Decimal(1_000_000), "billion": Decimal(1_000_000_000), "bn": Decimal(1_000_000_000),
           "b": Decimal(1_000_000_000)}
_CURRENCIES = {"US$": "USD", "$": "USD", "USD": "USD", "C$": "CAD", "CA$": "CAD", "CAD": "CAD",
               "A$": "AUD", "€": "EUR", "EUR": "EUR", "£": "GBP", "GBP": "GBP", "CHF": "CHF"}


@dataclass(frozen=True)
class Guidance:
    metric: str
    period: str  # fy2026 | h2_2026 | q4_2026
    year: int
    low: Decimal | None
    base: Decimal
    high: Decimal | None
    currency: str
    quote: str
    period_read: str = "explicito"

    @property
    def input_key(self) -> str:
        return f"guidance.{self.metric}.{self.period}"


def _amount(num: str, scale: str | None, metric: str) -> Decimal:
    value = Decimal(num.replace(",", ""))
    if metric == "eps":
        return value  # por acción: sin escala
    return value * _SCALES.get((scale or "").lower(), Decimal(1))


_BARE_YEAR = re.compile(r"(?<![\d-])(20\d{2})(?![\d-])")
# «compared with fourth quarter 2025», «up from $X in 2025»: el periodo de comparación no es el previsto.
_COMPARISON = re.compile(
    r"\b(?:compared\s+(?:with|to)|versus|vs\.?|(?:up|down)\s+from|from|frente\s+a|comparad\w+\s+con|"
    r"en\s+comparaci[oó]n\s+con|respecto\s+(?:a|de))\s+[^,.;]*", re.I)
# Fechas de publicación «(October 22, 2026)» y normas «ASU 2016-09»: no son periodos.
_DATED = re.compile(
    r"\b(?:january|february|march|april|may|june|july|august|september|october|november|december)\s+\d{1,2},\s*20\d{2}"
    r"|\b\d{1,2}\s+de\s+(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre)"
    r"\s+de\s+20\d{2}", re.I)


def _period_end(key: str) -> date:
    kind, year = key.split("_")[0] if "_" in key else key[:2], int(key[-4:])
    if kind.startswith("q"):
        month = int(kind[1]) * 3
        return date(year, month, 30 if month in (6, 9) else 31)
    if kind == "h1":
        return date(year, 6, 30)
    return date(year, 12, 31)
_CURRENT_YEAR = re.compile(
    r"\b(full[\s-]year|annual|for the year|remainder of the year|ejercicio\s+en\s+curso|año\s+en\s+curso|"
    r"ejercicio\s+completo|año\s+completo|conjunto\s+del\s+(?:año|ejercicio)|resto\s+del\s+(?:año|ejercicio))\b", re.I)


def _explicit_periods(text: str) -> list[tuple[str, int]]:
    found: list[tuple[str, int]] = []
    for m in _YEAR_PERIOD.finditer(text):
        if m.group("hy"):
            year = int(m.group("hy"))
            found.append((f"h{1 if m.group('half').lower() == 'first' else 2}_{year}", year))
        elif m.group("qy"):
            year = int(m.group("qy"))
            found.append((f"q{_QUARTERS[m.group('q').lower()]}_{year}", year))
        elif m.group("qny"):
            year = int(m.group("qny"))
            found.append((f"q{m.group('qn')}_{year}", year))
        elif m.group("hy_es"):
            year = int(m.group("hy_es"))
            found.append((f"h{1 if m.group('half_es').lower() == 'primer' else 2}_{year}", year))
        elif m.group("qy_es"):
            year = int(m.group("qy_es"))
            found.append((f"q{_QUARTERS[m.group('q_es').lower()]}_{year}", year))
        else:
            year = int(m.group("fy") or m.group("fy2") or m.group("fy_es"))
            found.append((f"fy{year}", year))
    return found


def _period(text: str, published: date, *, heading: tuple[str, int] | None = None) -> tuple[str, int, str] | None:
    """(clave, año, cómo se leyó) del periodo de la previsión, o None si no hay o es ambiguo.

    Por orden: periodo explícito (full year 2026, Q4 2026, second half of 2026);
    año suelto («2026 cash capital expenditures»); el título de la sección
    («Fourth Quarter 2026 Guidance» antes de las viñetas); «full-year/annual»
    sin año = el ejercicio del documento (se marca como leído así)."""
    text = _COMPARISON.sub(" ", text)
    explicit = [p for p in _explicit_periods(text) if _period_end(p[0]) >= published]
    if explicit:
        keys = {p[0] for p in explicit}
        return (explicit[0][0], explicit[0][1], "explicito") if len(keys) == 1 else None
    if _explicit_periods(text) and heading is None:
        return None  # solo periodos pasados: es un resultado
    text = _DATED.sub(" ", text)
    bare = {int(y) for y in _BARE_YEAR.findall(text) if int(y) >= published.year}
    if len(bare) == 1:
        year = bare.pop()
        return f"fy{year}", year, "año_suelto"
    if bare:
        return None
    if heading is not None:
        return heading[0], heading[1], "titulo_de_seccion"
    if _CURRENT_YEAR.search(text):
        return f"fy{published.year}", published.year, "ejercicio_del_documento"
    return None


def sentences(text: str) -> list[str]:
    flat = re.sub(r"\s+", " ", text or "").strip()
    # Viñetas y frases: «.», «;», «•», «o» de viñeta pegada no parten cifras con decimales.
    parts = re.split(r"(?<=[.;!?])\s+(?=[A-Z“\"(•])|\s*[•▪●]\s*", flat)
    return [p.strip() for p in parts if 20 <= len(p.strip()) <= 1200]


_PAST = re.compile(
    r"\b(was|were|totaled|totalled|increased|decreased|grew|reached|backlog|reported|achieved|generated|"
    r"recorded|delivered|ended|compared|alcanz\w+|registr\w+|ascendi\w+|totaliz\w+|obtuvo|sumó)\b",
    re.I,
)
WINDOW_BEFORE = 220
# Otra cantidad con moneda entre la métrica y la cifra: la métrica es de esa otra cantidad.
_OTHER_AMOUNT = re.compile(
    r"(?:US\$|C\$|A\$|\$|€|£)\s?\d|\d[\d.,]*\s*(?:mil\s+millones|millones|million|billion)\b", re.I)
_LOSS = re.compile(r"\b(?:losses?|p[eé]rdidas?)\b", re.I)
HEADING_REACH = 8  # viñetas bajo «Fourth Quarter 2026 Guidance»
WINDOW_AFTER = 100


def _window(sentence: str, start: int, end: int) -> tuple[str, int]:
    """Trozo de la frase alrededor de la cifra (la cita siempre la contiene)."""
    lo = max(0, start - WINDOW_BEFORE)
    hi = min(len(sentence), end + WINDOW_AFTER)
    if lo > 0:
        space = sentence.find(" ", lo)
        lo = space + 1 if 0 <= space < start else lo
    if hi < len(sentence):
        space = sentence.rfind(" ", end, hi)
        hi = space if space > end else hi
    return sentence[lo:hi].strip(), start - lo


def _metric_before(window: str, pos: int) -> tuple[str, int] | None:
    best: tuple[int, str, int] | None = None
    for key, rx in _METRIC_RE:
        for m in rx.finditer(window, 0, pos):
            distance = pos - m.end()
            if distance <= 120 and (best is None or distance < best[0]):
                best = (distance, key, m.end())
    return (best[1], best[2]) if best else None


def _scale_factor(word: str | None) -> Decimal:
    w = re.sub(r"\s+", " ", (word or "").lower())
    return _ES_SCALES.get(w) or _SCALES.get(w) or Decimal(1)


# (inicio, fin, bajo, base, alto, moneda, factor_escala, exige_escala)
_Candidate = tuple[int, int, "Decimal | None", Decimal, "Decimal | None", str, Decimal, bool]


def _amount_candidates(sentence: str) -> list[_Candidate]:
    """Cifras con moneda de la frase en los formatos SEC (moneda delante,
    millón/billón inglés) y europeo/ESEF (moneda detrás, millones de euros,
    número español). Rangos y cifras únicas; ante solape gana el tramo más
    largo (el rango sobre su cifra única interior)."""
    ranges: list[_Candidate] = []
    singles: list[_Candidate] = []
    blocked: list[tuple[int, int]] = []  # rangos invertidos: su interior tampoco es guía
    for m in _RANGE.finditer(sentence):
        scale_hi = m.group(6)
        lo = _amount(m.group(2), m.group(3) or scale_hi, "")
        hi = _amount(m.group(5), scale_hi or m.group(3), "")
        if hi < lo:
            blocked.append((m.start(), m.end()))
        else:
            ccy = _CURRENCIES.get(re.sub(r"\s", "", m.group("ccy") or "").upper(), "USD")
            ranges.append((m.start(), m.end(), lo, (lo + hi) / 2, hi, ccy,
                           _scale_factor(scale_hi or m.group(3)), False))
    for m in _SINGLE.finditer(sentence):
        base = _amount(m.group(3), m.group(4), "")
        ccy = _CURRENCIES.get(re.sub(r"\s", "", m.group("ccy") or "").upper(), "USD")
        singles.append((m.start(), m.end(), None, base, None, ccy, _scale_factor(m.group(4)), False))
    for m in _SUFFIX_RANGE.finditer(sentence):
        n1, s1, n2, s2, ccy_word = m.groups()
        lo = _eu_amount(n1, s1 or s2)
        hi = _eu_amount(n2, s2 or s1)
        if hi < lo:
            blocked.append((m.start(), m.end()))
        else:
            ccy = _EU_CURRENCIES.get(re.sub(r"\s+", " ", ccy_word.lower()), "EUR")
            ranges.append((m.start(), m.end(), lo, (lo + hi) / 2, hi, ccy,
                           _scale_factor(s2 or s1), True))
    for m in _SUFFIX_SINGLE.finditer(sentence):
        _cue, num, scale, ccy_word = m.groups()
        base = _eu_amount(num, scale)
        ccy = _EU_CURRENCIES.get(re.sub(r"\s+", " ", ccy_word.lower()), "EUR")
        singles.append((m.start(), m.end(), None, base, None, ccy, _scale_factor(scale), True))
    for m in _ES_PREFIX_RANGE.finditer(sentence):
        ccy_word, n1, s1, n2, s2 = m.groups()
        lo = _eu_amount(n1, s1 or s2)
        hi = _eu_amount(n2, s2 or s1)
        if hi < lo:
            blocked.append((m.start(), m.end()))
        else:
            ccy = "EUR" if ccy_word.strip() in ("€", "EUR") else "USD"
            ranges.append((m.start(), m.end(), lo, (lo + hi) / 2, hi, ccy,
                           _scale_factor(s2 or s1), True))
    # El rango manda sobre la cifra única interior («of $150 million» dentro
    # de «$150 million to $200 million»); entre rangos, el tramo más largo.
    ordered = sorted(ranges, key=lambda c: (-(c[1] - c[0]), c[0])) + \
        sorted(singles, key=lambda c: (-(c[1] - c[0]), c[0]))
    out: list[_Candidate] = []
    for cand in ordered:
        if any(cand[0] < kept[1] and kept[0] < cand[1] for kept in out):
            continue
        if any(cand[0] < end and start < cand[1] for start, end in blocked):
            continue
        out.append(cand)
    return sorted(out)


def extract_guidance(text: str, *, published: date) -> list[Guidance]:
    """Previsiones declaradas en ``text`` (deterministas, sin modelo)."""
    out: list[Guidance] = []
    seen: set[tuple[str, str]] = set()
    heading: tuple[str, int] | None = None
    heading_age = 99
    for sentence in sentences(text):
        heading_age += 1
        if (re.search(r"\b(guidance|outlook|perspectivas|previsiones|objetivos)\b", sentence, re.I)
                and not _amount_candidates(sentence) and len(sentence) <= 200):
            explicit = [p for p in _explicit_periods(sentence) if _period_end(p[0]) >= published]
            if len({p[0] for p in explicit}) == 1:
                heading, heading_age = explicit[0], 0
                continue
        if not _CUE.search(sentence):
            continue
        for start, end, low, base, high, currency, factor, needs_scale in _amount_candidates(sentence):
            window, pos = _window(sentence, start, end)
            metric_hit = _metric_before(window, pos)
            if re.match(r"\s*(?:per\s+(?:diluted\s+)?share|por\s+acci[oó]n)",
                        sentence[end:end + 30], re.I):
                metric_hit = ("eps", metric_hit[1] if metric_hit else pos)
            if metric_hit is None:
                continue
            metric, metric_end = metric_hit
            if metric in ("eps", "revenue", "operating_income", "free_cash_flow", "net_income") and re.search(
                    r"\b(?:adjusted|non-gaap|ajustad\w+)\b", window[max(0, metric_end - 60):pos], re.I):
                metric = f"adjusted_{metric}"
            if needs_scale and factor == 1 and metric not in ("eps", "adjusted_eps"):
                continue  # cifra europea sin escala: no se adivina la magnitud
            between = window[metric_end:pos]
            if _OTHER_AMOUNT.search(between) or _LOSS.search(between):
                # la métrica es de otra cifra más cercana («operating profit by $12.78 billion, and we expect
                # … RL operating losses of $18–19 billion»), o la cifra es una pérdida de otra línea
                continue
            if _PAST.search(between) or re.match(r"\W*(?:was|were|has been)\b", sentence[end:end + 20], re.I):
                continue  # un resultado o un backlog, no una previsión
            cue = [c for c in _CUE.finditer(window) if c.start() < pos + (end - start)]
            if not cue:
                continue
            period = _period(window, published, heading=heading if heading_age <= HEADING_REACH else None)
            if period is None and _CURRENT_YEAR.search(window[:pos]) and not _explicit_periods(
                    _COMPARISON.sub(" ", window)):
                # «annual / full-year guidance» sin año: el ejercicio en curso del documento.
                period = (f"fy{published.year}", published.year, "ejercicio_del_documento")
            if period is None:
                continue
            if metric in ("eps", "adjusted_eps") and factor != 1:
                low = low / factor if low is not None else None
                base, high = base / factor, high / factor if high is not None else None
            if base <= 0:
                continue
            key = (metric, period[0])
            if key in seen:
                continue
            seen.add(key)
            out.append(Guidance(metric=metric, period=period[0], year=period[1], low=low, base=base, high=high,
                                currency=currency, quote=window, period_read=period[2]))
    return out


def _published(doc: Any) -> date | None:
    value = getattr(doc, "published_at", None)
    if isinstance(value, datetime):
        return value.astimezone(UTC).date() if value.tzinfo else value.date()
    if isinstance(value, date):
        return value
    return None


def _official_document_source(doc: Any, company: Any) -> bool:
    from app.services.source_hierarchy_service import classify_source

    url = (doc.source_url or "").strip()
    try:
        parsed = urlsplit(url)
        ir_host = urlsplit(company.ir_url or "").hostname
    except ValueError:
        return False
    host = parsed.hostname
    if parsed.scheme != "https" or not host or parsed.username or parsed.password:
        return False
    # La etiqueta se puede escribir al subir un archivo: por sí sola no
    # basta. Para EDGAR, cuando hay CIK, la captura debe ser de ese emisor.
    if host in {"www.sec.gov", "sec.gov", "archives.sec.gov"}:
        filing = re.match(r"^/archives/edgar/data/(\d+)/", parsed.path, re.I)
        cik = str(company.cik or "").lstrip("0")
        return filing is not None and (not cik or filing[1].lstrip("0") == cik)
    if classify_source(url=url).rank == 1:
        return True
    # No inferir que es del emisor por empezar el sitio en 'ir.' ni porque
    # la ruta diga 'investors'. Hace falta el dominio de IR guardado.
    return bool(ir_host and (host == ir_host or host.endswith("." + ir_host)))


def _eligible_documents(db: Any, company: Any, tenant_id: int, today: date) -> Iterator[Any]:
    from sqlalchemy import func, select

    from app.models.entities import Document

    since = datetime.combine(today - timedelta(days=MAX_AGE_DAYS), datetime.min.time(), tzinfo=UTC)
    until = datetime.combine(today + timedelta(days=1), datetime.min.time(), tzinfo=UTC)
    rows = db.scalars(
        select(Document)
        .where(Document.tenant_id == tenant_id, Document.company_id == company.id,
               Document.retention_tombstoned_at.is_(None), Document.published_at >= since,
               Document.published_at < until,
               func.lower(Document.source_type).in_(_PRIMARY_GUIDANCE_TYPES))
        .order_by(Document.published_at.desc(), Document.id.desc())
        .execution_options(yield_per=MAX_DOCUMENTS)
    )
    try:
        yield from islice((doc for doc in rows if _official_document_source(doc, company)), MAX_DOCUMENTS)
    finally:
        rows.close()


def refresh_company_guidance(db: Any, company: Any, tenant_id: int, *, today: date | None = None) -> dict[str, Any]:
    """Extrae la guía de los documentos ingeridos y la guarda (la más reciente por clave)."""
    from sqlalchemy import select

    from app.models.entities import DocumentChunk
    from app.services.declared_input_service import DeclaredInput, DeclaredInputService

    today = today or date.today()
    docs = list(_eligible_documents(db, company, tenant_id, today))
    latest: dict[str, tuple[Guidance, Any, date]] = {}
    for doc in docs:
        published = _published(doc)
        if published is None or (today - published).days > MAX_AGE_DAYS:
            continue
        chunks = db.scalars(
            select(DocumentChunk.text)
            .where(DocumentChunk.tenant_id == tenant_id, DocumentChunk.document_id == doc.id)
            .order_by(DocumentChunk.chunk_index)
        ).all()
        for item in extract_guidance(" ".join(c or "" for c in chunks), published=published):
            if item.input_key not in latest:  # documentos del más reciente al más antiguo
                latest[item.input_key] = (item, doc, published)
    service = DeclaredInputService()
    stored: list[dict[str, Any]] = []
    for key, (item, doc, published) in sorted(latest.items()):
        url = (doc.source_url or "").strip() or None
        declared = DeclaredInput(
            input_key=key, segment_key="", low=item.low, base=item.base, high=item.high,
            unit=item.currency if item.metric not in ("eps", "adjusted_eps") else f"{item.currency}/share",
            method="extract", source_url=url, source_quote=item.quote,
            document_id=doc.id, as_of=published,
            metadata={"kind": "company_guidance", "metric": item.metric, "period": item.period,
                      "period_read": item.period_read,
                      "extractor": EXTRACTOR_VERSION, "document_title": doc.title or ""},
        )
        if service.validate(declared):
            continue
        result = service.upsert(db, company=company, tenant_id=tenant_id, item=declared)
        stored.append({"key": key, "action": result.reason, "base": str(item.base), "as_of": published.isoformat()})
    return {"documents": len(docs), "guidance": stored}


def read_company_guidance_rows(
    db: Any,
    company_id: int,
    tenant_id: int | None = None,
    *,
    current_only: bool = True,
    official_only: bool = False,
) -> list[Any]:
    """Lee guias ``guidance.*``: propias del tenant primero; si tiene 0, fallback oficial."""
    from sqlalchemy import select

    from app.models.declared_input_value import DeclaredInputValue
    from app.services.shared_public_fundamentals import shared_public_declared_inputs

    active_tenant = tenant_id if tenant_id not in (None, 0) else db.info.get("tenant_id")
    stmt = select(DeclaredInputValue).where(
        DeclaredInputValue.company_id == company_id,
        DeclaredInputValue.input_key.like("guidance.%"),
    )
    if active_tenant is not None:
        stmt = stmt.where(DeclaredInputValue.tenant_id == active_tenant)
    if current_only:
        stmt = stmt.where(DeclaredInputValue.superseded_at.is_(None))
    if official_only:
        stmt = stmt.where(DeclaredInputValue.method == "extract")
    rows = list(db.scalars(stmt.order_by(DeclaredInputValue.id)).all())
    if not rows and active_tenant is not None:
        rows = shared_public_declared_inputs(
            db,
            company_id,
            key_prefix="guidance.",
            current_only=current_only,
            tenant_id=active_tenant,
        )
    return rows
