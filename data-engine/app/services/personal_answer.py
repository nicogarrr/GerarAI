"""Preguntas sobre TUS datos («¿qué riesgo tengo?», «¿qué está barato?»).

Prueba real 2026-10-27, antes de este módulo:

* «¿qué está barato de mi watchlist?» → «no tengo acceso a tu watchlist»;
* «¿qué riesgo tengo?» → preguntaba si era riesgo personal o de salud;
* «¿cómo va mi cartera?» sin posiciones → «Selecciona la empresa o su
  ticker» en 0,1 s.

Aquí se detecta la intención personal (barato, watchlist, riesgo, cartera,
tesis, plan, fiscal) y se responde con ``build_user_context``:

1. Con LLM: el modelo recibe SOLO el contexto del usuario y la pregunta.
   La respuesta pasa una comprobación de anclaje: cada cifra tiene que estar
   en el contexto (misma cifra, con tolerancia de redondeo) y cada ticker
   también. Si algo no cuadra, no se muestra.
2. Sin LLM, con el LLM caído o con una respuesta no anclada: respuesta
   determinista construida con las mismas líneas del contexto.

Ninguna rama inventa: lo que no está en GerarAI se dice («sin valor justo»,
«aún sin ficha»).
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.schemas import ChatResponse
from app.services.user_context import (
    _THESIS_RATING_ES,
    _THESIS_STATUS_ES,
    UserContext,
    _pct_en,
    build_user_context,
    pct_es,
)

logger = logging.getLogger(__name__)

PROMPT_VERSION = "personal-context-v1"
MAX_ANSWER_CHARS = 1600


@dataclass(frozen=True)
class PersonalIntent:
    kind: str
    sections: tuple[str, ...]


_INTENT_SECTIONS: dict[str, tuple[str, ...]] = {
    "fiscal": ("fiscal",),
    "barato": ("watchlist", "cartera", "tesis", "avisos", "diario", "plan",
               "screener", "noticias", "insider", "propicks", "paper"),
    "watchlist": ("watchlist", "tesis"),
    "riesgo": ("cartera", "tesis", "avisos", "watchlist", "insider", "noticias"),
    "plan": ("plan", "cartera", "watchlist"),
    "tesis": ("tesis", "diario"),
    "cartera": ("cartera", "tesis", "avisos"),
    "general": ("cartera", "watchlist", "tesis", "avisos", "diario", "plan",
                "screener", "noticias", "insider", "propicks", "paper"),
}


def _fold(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", (text or "").lower()) if unicodedata.category(c) != "Mn"
    )


# Sobre el texto sin tildes y en minúsculas.
_PERSONAL = re.compile(r"\b(?:mi|mis|me|tengo|tenga|corro|estoy|voy|llevo|my|i have)\b")
_IMPERATIVE_ORDER = re.compile(r"^\W*(?:compra|vende|ejecuta|buy|sell|vender|comprar)\b")
_CONCEPT = re.compile(r"\b(?:que es|que son|que significa|como se calcula|en que consiste|define|explica(?:me)?)\b")
_FISCAL = re.compile(
    r"\b(?:fiscal\w*|impuestos?|hacienda|irpf|renta \d{4}|declaracion de la renta|modelo 720|plusvalias?|"
    r"retencion(?:es)?|retien\w*|retenid\w*|declarar\w*|compensab\w*|compensar\w*|base del ahorro|(?:ganancias?|perdidas?)(?: y (?:ganancias?|perdidas?))? patrimonial(?:es)?)\b"
)
# «¿Cuánto IRPF pagaré este año?», «¿qué impuestos pago?»: el verbo en primera
# persona ya hace la pregunta personal aunque no haya «mi» ni «me».
_FISCAL_SELF_VERB = re.compile(r"\b(?:pagare|pague|pago|pagamos|he pagado|declarare|declaro|debo|puedo)\b")
_LATENT_GAIN = re.compile(r"\b(?:plusvalias?|ganancias?|perdidas?|minusvalias?)\s+(?:latentes?|no\s+realizadas?|potencial\w*)\b")
# «¿Cuánto he ganado en 2025?»: con un ejercicio concreto es la ganancia
# realizada de ese año (bloque fiscal), no la rentabilidad acumulada de hoy.
_YEAR_GAIN = re.compile(r"\b(?:(?:he|hemos)\s+(?:ganado|perdido)|gane|perdi)\b")
_GAIN_YEAR = re.compile(r"\b(?:20\d{2}|(?:el )?(?:ano|ejercicio) pasado)\b")
# Inglés (solo con el inglés elegido): «How much tax did I pay in 2025?»,
# «my capital gains for 2026», «How much did I make last year?».
_FISCAL_EN = re.compile(
    r"\b(?:tax(?:es)?|irpf|capital gains?|realized (?:gains?|loss(?:es)?)|withholding|withheld|"
    r"tax (?:summary|report|return))\b"
)
_FISCAL_SELF_EN = re.compile(r"\b(?:(?:did|do|will|have|should) i (?:pay|paid|owe|declare)|i (?:paid|owe))\b")
_YEAR_GAIN_EN = re.compile(r"\b(?:(?:did|have) i (?:gain|make|earn|lose|made|gained|earned|lost)|i (?:made|gained|earned|lost))\b")
_GAIN_YEAR_EN = re.compile(r"\b(?:20\d{2}|last year|this year)\b")


def _english() -> bool:
    from app.core.i18n import current_language

    return current_language() == "en"


def _fiscal_en(text: str) -> bool:
    """Pregunta fiscal propia en inglés (texto ya sin tildes y en minúsculas)."""
    if _LATENT_GAIN.search(text) or re.search(r"\bunreali[sz]ed\b", text):
        return False
    fiscal = bool(_FISCAL_EN.search(text)) and bool(_PERSONAL.search(text) or _FISCAL_SELF_EN.search(text))
    return fiscal or bool(_YEAR_GAIN_EN.search(text) and _GAIN_YEAR_EN.search(text))


_CHEAP = re.compile(
    r"\b(?:barat\w*|infravalorad\w*|margen de seguridad|descuento|oportunidad\w*|chollo\w*|"
    r"zona de compra|niveles? dca|[1-4]x|que (?:compro|debo comprar|deberia comprar|comprar|me compro)|"
    r"donde (?:meto|invierto|pongo|aporto)|cheap|undervalued)\b"
)
_WATCHLIST = re.compile(
    r"\b(?:watch\s?-?list|lista de seguimiento|seguimiento|(?:valores|empresas|acciones) que sigo)\b"
    # «¿Qué empresas sigo?», «which companies am I following?»: iban al modelo general.
    r"|\b(?:que|cuales|cuant[ao]s)\s+(?:valores|empresas|acciones|companias)\s+(?:sigo|vigilo|tengo\s+en\s+vigilancia)\b(?!\s+\w+(?:ando|iendo)\b)"
    r"|\b(?:companies|stocks|tickers|names)\s+(?:am\s+i|i\s*'?m|do\s+i)\s+(?:following|follow|watching|watch|tracking|track)\b"
)
_RISK = re.compile(
    r"\b(?:riesgos?|arriesgad\w*|expuest\w*|exposicion|concentrad\w*|concentracion|vulnerab\w*|"
    r"me preocupa\w*|drawdown|risk\w*)\b"
)
# «¿Dónde debería recortar posición?»: pregunta sobre la cartera y sus niveles DCA de recorte.
# Exige un anclaje financiero (posesión, cartera, zona de recorte, DCA, acciones, importe o %) o
# «posición» con un verbo de decisión sobre la propia cartera (debería/debo/conviene/toca), y excluye
# el recorte de imágenes y textos («recortar posiciones en una foto», «recorta la frase»).
_TRIM = re.compile(r"\brecort\w*\b")
_TRIM_ANCHOR = re.compile(
    r"\b(?:mi|mis|cartera|zona de recorte|dca|acciones|accion)\b|%|€|\b(?:eur|usd)\b"
)
_TRIM_DECISION = re.compile(r"\bposicion\w*\b.*\b(?:deberia|deberias|debo|conviene|toca)\b|\b(?:deberia|debo|conviene|toca)\b.*\bposicion\w*\b")
_TRIM_NOT_FINANCIAL = re.compile(
    r"\b(?:imagen\w*|foto\w*|fotograf\w*|documento\w*|texto\w*|photoshop|frase\w*|parrafo\w*|pdf|"
    r"video\w*|pantalla|captura\w*|archivo\w*|pagina\w*|diapositiva\w*|audio|canci\w*)\b"
)
_PLAN = re.compile(r"\b(?:aportacion\w*|aportar|plan de inversion|mi plan|cuanto (?:aporto|invierto|meto))\b")
_THESES = re.compile(r"\b(?:mis tesis|tesis (?:activas|abiertas|vigentes)|invalidacion|invalida\w*)\b")
_PORTFOLIO = re.compile(
    r"\b(?:cartera|mis (?:posiciones|acciones|inversiones|holdings)|como voy|portfolio|p&l)\b"
)
_GENERAL = re.compile(r"\b(?:que sabes de mi|mis datos|que tengo|resumen de lo mio)\b")


def detect_personal_intent(question: str) -> PersonalIntent | None:
    """Intención sobre los datos propios, o None si la pregunta no es personal."""
    text = _fold(question)
    if not text.strip() or _IMPERATIVE_ORDER.search(text):
        return None
    personal = bool(_PERSONAL.search(text))
    concept = bool(_CONCEPT.search(text))
    kind: str | None = None
    fiscal = bool(_FISCAL.search(text)) and (personal or "resumen" in text or bool(_FISCAL_SELF_VERB.search(text)))
    if _LATENT_GAIN.search(text):
        # «¿Cuál es mi plusvalía latente?»: lo no realizado es la rentabilidad
        # de las posiciones abiertas, no el bloque fiscal de lo vendido.
        fiscal = False
    year_gain = bool(_YEAR_GAIN.search(text) and _GAIN_YEAR.search(text)) and not concept
    if fiscal or year_gain or (not concept and _english() and _fiscal_en(text)):
        kind = "fiscal"
    elif _CHEAP.search(text) and not concept:
        kind = "barato"
    elif _WATCHLIST.search(text) and not concept:
        kind = "watchlist"
    elif (
        (_RISK.search(text) and (personal or _PORTFOLIO.search(text)))
        or (
            _TRIM.search(text)
            and (_TRIM_ANCHOR.search(text) or _TRIM_DECISION.search(text))
            and not _TRIM_NOT_FINANCIAL.search(text)
        )
    ) and not concept:
        kind = "riesgo"
    elif _PLAN.search(text) and not concept:
        kind = "plan"
    elif _THESES.search(text) and personal:
        kind = "tesis"
    elif _PORTFOLIO.search(text) and (personal or "la cartera" in text) and not concept:
        kind = "cartera"
    elif _GENERAL.search(text):
        kind = "general"
    if kind is None:
        return None
    return PersonalIntent(kind=kind, sections=_INTENT_SECTIONS[kind])


# ------------------------------------------------------------- anclaje

_NUMBER_RE = re.compile(r"(?<![\w.,])[-+−]?\d{1,3}(?:\.\d{3})+(?:,\d+)?|(?<![\w.,])[-+−]?\d+(?:[.,]\d+)?")
_TICKER_RE = re.compile(r"\b[A-Z][A-Z0-9]{1,5}(?:\.[A-Z]{1,2})?\b")


def _parse_number(raw: str) -> float | None:
    token = raw.replace("−", "-").lstrip("+")
    if re.fullmatch(r"-?\d{1,3}(?:\.\d{3})+(?:,\d+)?", token):
        token = token.replace(".", "").replace(",", ".")
    else:
        token = token.replace(",", ".")
    try:
        return float(token)
    except ValueError:
        return None


_UNIT_AFTER_RE = re.compile(r"\s*(?:%|€|\$|eur\b|usd\b|gbp\b|gbx\b|pp\b|puntos\b)", re.IGNORECASE)


def _numbers_with_unit(text: str) -> list[tuple[float, bool]]:
    out = []
    for match in _NUMBER_RE.finditer(text or ""):
        value = _parse_number(match.group(0))
        if value is not None:
            out.append((value, bool(_UNIT_AFTER_RE.match(text, match.end()))))
    return out


def numbers_in(text: str) -> list[float]:
    return [value for value, _ in _numbers_with_unit(text)]


def _trivial(value: float, has_unit: bool) -> bool:
    """Recuentos, días y años sin unidad: no son cifras que haya que anclar.

    Un número con % o divisa detrás («26 %», «12 EUR») siempre se ancla.
    """
    if has_unit or value != int(value):
        return False
    magnitude = abs(int(value))
    return magnitude <= 31 or 1990 <= magnitude <= 2100


def ungrounded_numbers(answer: str, context_text: str) -> list[float]:
    allowed = [abs(v) for v in numbers_in(context_text)]
    missing = []
    for value, has_unit in _numbers_with_unit(answer):
        if _trivial(value, has_unit):
            continue
        target = abs(value)
        if not any(abs(target - c) <= max(0.011, 0.005 * c) for c in allowed):
            missing.append(value)
    return missing


_UNIT_CLASS_RE = re.compile(
    r"\s*(?:(%|pp\b|puntos\b|por ciento\b)|(€|\$|eur\b|usd\b|gbp\b|gbx\b|euros?\b|d[óo]lar(?:es)?\b)"
    r"|(mil millones\b|millones\b))",
    re.IGNORECASE,
)


def _unit_class(text: str, end: int) -> str | None:
    match = _UNIT_CLASS_RE.match(text, end)
    if not match:
        return None
    if match.group(1):
        return "pct"
    if match.group(2):
        return "moneda"
    return "millones" if match.group(3).lower() == "millones" else "mil millones"


def unit_mismatched_numbers(answer: str, context_text: str) -> list[float]:
    """Cifras de la respuesta con unidad que el contexto solo trae sin esa unidad.

    ``ungrounded_numbers`` ancla por valor: «8 %» pasa si el contexto dice «8 de
    octubre». Aqui una cifra con % / divisa / escala debe encontrar en el
    contexto el mismo valor con la misma clase de unidad. Solo MIDE: la guarda
    real no cambia. Devuelve valores, nunca texto.
    """
    anchored: list[tuple[float, str]] = []
    for match in _NUMBER_RE.finditer(context_text or ""):
        value = _parse_number(match.group(0))
        unit = _unit_class(context_text, match.end())
        if value is not None and unit:
            anchored.append((abs(value), unit))
    loose = []
    for match in _NUMBER_RE.finditer(answer or ""):
        value = _parse_number(match.group(0))
        unit = _unit_class(answer, match.end())
        if value is None or not unit:
            continue
        target = abs(value)
        if not any(u == unit and abs(target - c) <= max(0.011, 0.005 * c) for c, u in anchored):
            loose.append(value)
    return loose


_MONTH_NAMES = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)
# Nombre completo solo en minusculas para la RESPUESTA: «Julio»/«Mayo» con
# mayuscula son nombres propios, no meses (en es-ES el mes va en minuscula; un
# mes al inicio de frase con mayuscula en la respuesta se pierde: falso
# negativo declarado, se mide de menos, nunca de mas). El CONTEXTO se compara
# con IGNORECASE: ahi un mes con mayuscula («Octubre 2026») si debe anclar,
# porque el coste de contar «Mayo S.A.» como mes en el contexto es solo
# medir de menos, nunca ensuciar el log con falsos positivos.
_MONTH_FULL_RE = re.compile(r"\b(?:" + "|".join(_MONTH_NAMES) + r")\b")
_MONTH_FULL_CI_RE = re.compile(r"\b(?:" + "|".join(_MONTH_NAMES) + r")\b", re.IGNORECASE)
# Abreviatura solo con ano de 4 cifras pegado («1 oct 2026», «oct 2026»): sin
# ano, «el mar 3 metros» o el «may» ingles no son mes. COTA SUPERIOR conocida:
# «may 2026» en ingles (modal + ano) sigue contando; NO endurecer tal cual.
_YEAR = r"(?:19|20)\d\d"
_MONTH_ABBR_RE = re.compile(
    r"(?<!\w)(ene|feb|mar|abr|may|jun|jul|ago|sep|sept|oct|nov|dic)\.?(?=\s+" + _YEAR + r"(?!\d))",
    re.IGNORECASE,
)


def _month_index(token: str) -> int | None:
    # Los grupos que recibe (nombre completo o abreviatura) nunca traen el punto.
    prefix = token.lower()[:3]
    for index, name in enumerate(_MONTH_NAMES, 1):
        if name.startswith(prefix):
            return index
    return None


def _months_of(text: str, full_re=_MONTH_FULL_RE) -> set[int]:
    found = {_month_index(m.group(0)) for m in full_re.finditer(text or "")}
    for match in _MONTH_ABBR_RE.finditer(text or ""):
        found.add(_month_index(match.group(1)))
    return {m for m in found if m is not None}


# Par «dia mes»: la guarda de cifras no ancla los dias (1-31 son triviales) y
# la sonda de meses ancla solo el MES: «el 23 oct 2026» pasa con un contexto
# «(24 oct 2026)». Formas medidas: «1 oct 2026», «1 oct», «8 de octubre»,
# «8 de octubre de 2026». El dia va delante (la forma inglesa «Oct 24» no
# casa). Misma regla de mayusculas que los meses: la RESPUESTA solo cuenta
# meses en minusculas; el CONTEXTO se lee con IGNORECASE.
_MONTH_TOKEN_RE = (
    r"(enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|"
    r"noviembre|diciembre|ene|feb|mar|abr|may|jun|jul|ago|sept|sep|oct|nov|dic)"
)
_DAY_MONTH_RE = re.compile(
    r"(?<![\d.])(\d{1,2})\s+(?:de\s+)?" + _MONTH_TOKEN_RE
    + r"\b\.?(?:\s+(?:de\s+)?(" + _YEAR + r")(?!\d))?"
)
_DAY_MONTH_CI_RE = re.compile(
    r"(?<![\d.])(\d{1,2})\s+(?:de\s+)?" + _MONTH_TOKEN_RE
    + r"\b\.?(?:\s+(?:de\s+)?(" + _YEAR + r")(?!\d))?",
    re.IGNORECASE,
)


def _day_months_of(text: str, pattern) -> set[tuple[int, int, int | None]]:
    out = set()
    for match in pattern.finditer(text or ""):
        day = int(match.group(1))
        if not 1 <= day <= 31:  # un dia fuera de rango nunca es fecha medible
            continue
        month = _month_index(match.group(2))
        if month is None:
            continue
        out.add((day, month, int(match.group(3)) if match.group(3) else None))
    return out


def sign_mismatched_numbers(answer: str, context_text: str) -> list[float]:
    """Cifras con unidad de la respuesta cuyo SIGNO contradice el contexto.

    Las guardas anclan en absoluto a proposito (un coste «-7 EUR» ancla
    «7 EUR»); eso deja pasar un giro de direccion («sube un 8 %» contra un
    contexto «-8 %»). Una cifra con unidad solo se marca si su valor CON
    signo no ancla pero su negacion si. COTA SUPERIOR: el mismo absoluto
    con otro signo puede ser legitimo (costes, pesos); NO endurecer la
    aceptacion con esta funcion tal cual. Solo MIDE: devuelve valores,
    nunca texto.
    """
    allowed = numbers_in(context_text)
    flipped = []
    for value, has_unit in _numbers_with_unit(answer):
        if not has_unit or value == 0:
            continue
        if any(abs(value - c) <= max(0.011, 0.005 * abs(c)) for c in allowed):
            continue
        if any(abs(-value - c) <= max(0.011, 0.005 * abs(c)) for c in allowed):
            flipped.append(value)
    return flipped


_CURRENCY_AFTER_RE = re.compile(
    r"\s*(?:(€|eur\b|euros?\b)|(\$|usd\b|d[óo]lar(?:es)?\b)|(gbp\b)|(gbx\b))",
    re.IGNORECASE,
)


def _currency_class(text: str, end: int) -> str | None:
    match = _CURRENCY_AFTER_RE.match(text, end)
    if not match:
        return None
    if match.group(1):
        return "EUR"
    if match.group(2):
        return "USD"
    if match.group(3):
        return "GBP"
    return "GBX"


def currency_mismatched_numbers(answer: str, context_text: str) -> list[float]:
    """Cifras con divisa explicita que anclan por valor pero con OTRA divisa.

    ``unit_mismatched_numbers`` trata €/$/gbp como una sola clase «moneda»:
    «40 $» ancla contra un contexto «40 €». Aqui una cifra con divisa
    explicita debe encontrar el mismo valor con la MISMA divisa en el contexto.
    Si el valor no ancla con ninguna divisa ya lo cuenta
    ``unit_mismatched_numbers`` y no se repite aqui. COTA SUPERIOR: «$» y
    «dólar» se leen como USD aunque puedan ser otra divisa dolar (AUD,
    CAD...), y un contexto que repite el valor sin divisa no ancla; NO
    endurecer la aceptacion con esta funcion tal cual. Solo MIDE: devuelve
    valores, nunca texto.
    """
    anchored: list[tuple[float, str]] = []
    for match in _NUMBER_RE.finditer(context_text or ""):
        value = _parse_number(match.group(0))
        currency = _currency_class(context_text, match.end())
        if value is not None and currency:
            anchored.append((abs(value), currency))
    loose = []
    for match in _NUMBER_RE.finditer(answer or ""):
        value = _parse_number(match.group(0))
        currency = _currency_class(answer, match.end())
        if value is None or not currency:
            continue
        target = abs(value)
        if not any(abs(target - c) <= max(0.011, 0.005 * c) for c, _cur in anchored):
            continue  # sin anclaje de valor: ya lo cuenta unit_mismatched_numbers
        if not any(cur == currency and abs(target - c) <= max(0.011, 0.005 * c) for c, cur in anchored):
            loose.append(value)
    return loose


def unanchored_months(answer: str, context_text: str) -> list[int]:
    """Meses de la respuesta que el contexto no menciona.

    La guarda de cifras no ve las fechas en palabra: «en noviembre» pasa aunque
    el contexto diga «octubre». Cada mes de la respuesta (nombre completo en
    minusculas, o abreviatura con ano pegado como «1 oct 2026») debe aparecer
    en el contexto. Solo MIDE: la guarda real no cambia. COTA SUPERIOR: casos
    como el «may 2026» ingles (modal + ano) cuentan como mes; NO endurecer la
    aceptacion con esta funcion tal cual. Devuelve indices 1-12, nunca texto.
    """
    context_months = _months_of(context_text, _MONTH_FULL_CI_RE)
    return sorted(_months_of(answer) - context_months)


def unanchored_day_months(answer: str, context_text: str) -> list[tuple[int, int]]:
    """Pares «dia mes» de la respuesta que el contexto no trae como par.

    La guarda de cifras no ancla los dias (1-31 son triviales) y
    ``unanchored_months`` ancla solo el MES por pertenencia: «KKR cerro el
    23 oct 2026» pasa con un contexto «cierre 120,00 USD (24 oct 2026)»
    (23 es trivial, «oct» ancla, 2026 es trivial). Cada par «dia mes» de la
    respuesta debe existir como par en el contexto; si la fecha trae ano, el
    TRIO (dia, mes, ano) debe casar exactamente. Solo MIDE: la guarda real
    no cambia. COTA SUPERIOR: la forma inglesa («Oct 24», mes delante) no se
    mide, los ordinales en palabra («primer trimestre») no se miden, un dia
    fuera de 1-31 no casa, el mes en mayuscula en la respuesta no se mide
    (misma cota que los meses) y el «may» ingles cuenta como mayo (misma
    cota conocida que los meses): se mide de menos, nunca de mas. Devuelve
    pares (dia, mes), nunca texto.
    """
    context = _day_months_of(context_text, _DAY_MONTH_CI_RE)
    context_pairs = {(day, month) for day, month, _year in context}
    loose = set()
    for day, month, year in _day_months_of(answer, _DAY_MONTH_RE):
        if year is not None:
            if (day, month, year) not in context:
                loose.add((day, month))
        elif (day, month) not in context_pairs:
            loose.add((day, month))
    return sorted(loose)


# Atribucion superlativa de peso: «tu mayor posicion/peso es TICKER». Estrecho
# a proposito (solo «mayor posicion»/«mayor peso»): «mayor riesgo» no es una
# afirmacion de peso y queda fuera; la primera sigla tras la frase se toma
# como el ticker atribuido. COTA SUPERIOR declarada en superlative_weight_mismatch.
_SUPERLATIVE_WEIGHT_RE = re.compile(
    r"\bmayor (?:posición|peso)\b[^.\n]{0,40}?(\b[A-Z][A-Z0-9]{1,5}(?:\.[A-Z]{1,2})?\b)"
)
# Lineas de posicion del pack: «- ASTS (AST SpaceMobile), peso 40,0 %, ...».
_PACK_WEIGHT_RE = re.compile(
    r"(?m)^- ([A-Z][A-Z0-9]{1,5}(?:\.[A-Z]{1,2})?) \([^)]*\), peso ([\d.,]+) %"
)


def superlative_weight_mismatch(answer: str, context_text: str) -> list[str]:
    """Tickers atribuidos como «mayor posicion/peso» sin serlo en el contexto.

    Las guardas anclan cifras y siglas una a una, pero no la ATRIBUCION:
    «tu mayor posicion es BN con un 40,0 %» pasa con un pack donde BN pesa
    un 25,0 % y ASTS un 40,0 %. Cada afirmacion «mayor posicion/peso ... TICKER»
    se contrasta con las lineas de posicion del pack: el ticker atribuido debe
    tener el peso maximo (con la tolerancia de redondeo de siempre, que cubre
    empates). Un ticker atribuido que el pack no pesa no se juzga aqui (si es
    ajeno ya lo cuenta la serie de siglas). COTA SUPERIOR: el patron es
    estrecho (otros ordenes de frase no se miden: se mide de menos), y un pack
    sin lineas de posicion no ancla. Solo MIDE: devuelve siglas, nunca texto.
    """
    weights: dict[str, float] = {}
    for match in _PACK_WEIGHT_RE.finditer(context_text or ""):
        value = _parse_number(match.group(2))
        if value is not None:
            weights[match.group(1)] = value
    if not weights:
        return []
    top = max(weights.values())
    loose = []
    for match in _SUPERLATIVE_WEIGHT_RE.finditer(answer or ""):
        ticker = match.group(1)
        if ticker in weights and top - weights[ticker] > max(0.011, 0.005 * top):
            loose.append(ticker)
    return loose

# Atribucion extrema de P&L: «tu peor/mejor posicion es TICKER». Mismo patron
# estrecho que _SUPERLATIVE_WEIGHT_RE: la primera sigla tras la frase es el
# ticker atribuido; otros ordenes de frase no se miden.
_EXTREME_PNL_RE = re.compile(
    r"\b(peor|mejor) posición\b[^.\n]{0,40}?(\b[A-Z][A-Z0-9]{1,5}(?:\.[A-Z]{1,2})?\b)"
)
# Lineas de posicion del pack con P&L en %: «- ONDS (...), peso 4,0 %, valor
# 400,00 EUR, P&L -200,00 EUR (-33,3 %), ...». La divisa es la base de la
# cartera (money_es imprime el codigo tal cual); la retroreferencia exige la
# MISMA en valor y P&L, y «¿divisa?» no casa. Sin P&L no hay par para ese ticker.
_PACK_PNL_RE = re.compile(
    r"(?m)^- ([A-Z][A-Z0-9]{1,5}(?:\.[A-Z]{1,2})?) \([^)]*\), peso [\d.,]+ %, valor [\d.,]+ ([A-Z]{3}), "
    r"P&L [+-]?[\d.,]+ \2 \(([+-]?[\d.,]+) %\)"
)


def extreme_pnl_mismatch(answer: str, context_text: str) -> list[str]:
    """Tickers atribuidos como «peor/mejor posicion» sin serlo en el contexto.

    Mismo hueco de atribucion que ``superlative_weight_mismatch`` pero sobre el
    P&L % de cada posicion: «tu peor posicion es ASTS con un P&L de -33,3 %»
    pasa las guardas con un pack donde el -33,3 % es de ONDS y ASTS va +60,0 %.
    «peor» contrasta contra el minimo y «mejor» contra el maximo, con la
    tolerancia de redondeo habitual (cubre empates). Un ticker sin P&L en el
    pack no se juzga aqui. COTA SUPERIOR: patron estrecho (se mide de menos) y
    el P&L % del pack ya viene firmado, asi que la comparacion es directa;
    NO endurecer la aceptacion con esta funcion tal cual. Solo MIDE: devuelve
    siglas, nunca texto.
    """
    pnls: dict[str, float] = {}
    for match in _PACK_PNL_RE.finditer(context_text or ""):
        value = _parse_number(match.group(3))
        if value is not None:
            pnls[match.group(1)] = value
    if not pnls:
        return []
    top = max(pnls.values())
    bottom = min(pnls.values())
    loose = []
    for match in _EXTREME_PNL_RE.finditer(answer or ""):
        ticker = match.group(2)
        if ticker not in pnls:
            continue
        gap = (pnls[ticker] - bottom) if match.group(1) == "peor" else (top - pnls[ticker])
        if gap > max(0.011, 0.005 * abs(top if match.group(1) == "mejor" else bottom)):
            loose.append(ticker)
    return loose

# Atribucion superlativa de sector: «tu mayor sector es NOMBRE». Las guardas
# anclan cifras y siglas, pero el NOMBRE del sector es texto libre: «tu mayor
# sector es Financials con un 40,0 %» pasa con un pack donde el 40,0 % es de
# Communication Services. Estrecho a proposito (solo «mayor sector»): la
# primera frase nominal en mayusculas tras la marca es el sector atribuido.
_SECTOR_CLAIM_RE = re.compile(
    r"\bmayor sector\b[^.\n]{0,40}?\b([A-Z][A-Za-z&]*(?: [A-Z][A-Za-z&]*){0,3})"
)
# Linea de sectores del pack: «- Peso por sector: Communication Services
# 40,0 %; Industrials 28,0 %.». Cada entrada es «Nombre pct %».
_PACK_SECTOR_RE = re.compile(r"(?m)^- Peso por sector: (.+?)\.?$")
_PACK_SECTOR_ITEM_RE = re.compile(r"^(.+?) ([\d.,]+) %$")


def sector_claim_mismatch(answer: str, context_text: str) -> list[str]:
    """Sectores atribuidos como «mayor sector» sin serlo en el contexto.

    Mismo hueco de atribucion que ``superlative_weight_mismatch`` pero sobre
    los nombres de sector, que son texto libre para las guardas: «tu mayor
    sector es Financials con un 40,0 %» pasa las guardas con un pack donde el
    40,0 % es de Communication Services y Financials pesa 25,0 %. Cada
    afirmacion «mayor sector ... NOMBRE» se contrasta con la linea «Peso por
    sector» del pack: el nombre atribuido debe tener el peso maximo (con la
    tolerancia de redondeo de siempre, que cubre empates). Un sector
    atribuido que el pack no nombra no se juzga aqui. COTA SUPERIOR: el
    patron es estrecho (otros ordenes de frase, nombres de mas de 4 palabras
    o con minusculas no se miden: se mide de menos), la comparacion de
    nombres es exacta y un pack sin linea de sectores no ancla. Solo MIDE:
    devuelve nombres del pack, nunca texto de la respuesta.
    """
    weights: dict[str, float] = {}
    line = _PACK_SECTOR_RE.search(context_text or "")
    if line:
        for part in line.group(1).split(";"):
            item = _PACK_SECTOR_ITEM_RE.match(part.strip())
            if item:
                value = _parse_number(item.group(2))
                if value is not None:
                    weights[item.group(1)] = value
    if not weights:
        return []
    top = max(weights.values())
    loose = []
    for match in _SECTOR_CLAIM_RE.finditer(answer or ""):
        name = match.group(1)
        if name in weights and top - weights[name] > max(0.011, 0.005 * top):
            loose.append(name)
    return loose

# Atribucion de «lo mas barato» de la watchlist: el margen de seguridad mas
# alto. Las guardas anclan la cifra y la sigla, pero no la ATRIBUCION: «lo mas
# barato de tu watchlist es AAPL con un margen del +25,0 %» pasa con un pack
# donde AAPL tiene -30,0 % y el +25,0 % es de KKR/POOL. Estrecho a proposito
# (solo «mas barat[oa]»): la primera sigla tras la frase es el ticker
# atribuido; «mejor margen» u otros ordenes no se miden.
_CHEAPEST_RE = re.compile(
    r"\bm[aá]s barat[oa]\b[^.\n]{0,40}?(\b[A-Z][A-Z0-9]{1,5}(?:\.[A-Z]{1,2})?\b)"
)
# Lineas de watchlist del pack con margen parseable: «- KKR (KKR & Co.),
# cierre 120,00 USD (24 oct 2026), valor justo 160,00 USD (Tesis publicada
# v2), margen de seguridad +25,0 %, ...». Sin «margen de seguridad X %» no
# hay par para ese ticker («margen no calculado», «sin valor justo»).
_PACK_MOS_RE = re.compile(
    r"(?m)^- ([A-Z][A-Z0-9]{1,5}(?:\.[A-Z]{1,2})?) \([^)]*\), .*?margen de seguridad ([+-]?[\d.,]+) %"
)


def watchlist_cheapest_mismatch(answer: str, context_text: str) -> list[str]:
    """Tickers atribuidos como «lo mas barato» de la watchlist sin serlo.

    Mismo hueco de atribucion que ``superlative_weight_mismatch`` pero sobre
    el margen de seguridad de cada valor de la watchlist: «lo mas barato de
    tu watchlist es AAPL con un margen del +25,0 %» pasa las guardas con un
    pack donde AAPL tiene -30,0 % y el +25,0 % es de KKR/POOL. El ticker
    atribuido debe tener el margen maximo del pack (con la tolerancia de
    redondeo de siempre, que cubre empates). Un ticker sin margen parseable
    en el pack no se juzga aqui. COTA SUPERIOR: patron estrecho (solo «mas
    barat[oa]»; «mejor margen» o nombres de compania no se miden: se mide de
    menos), un margen maximo negativo compara contra su valor absoluto y un
    pack sin lineas de margen no ancla. Solo MIDE: devuelve siglas, nunca
    texto.
    """
    margins: dict[str, float] = {}
    for match in _PACK_MOS_RE.finditer(context_text or ""):
        value = _parse_number(match.group(2))
        if value is not None:
            margins[match.group(1)] = value
    if not margins:
        return []
    top = max(margins.values())
    loose = []
    for match in _CHEAPEST_RE.finditer(answer or ""):
        ticker = match.group(1)
        if ticker in margins and top - margins[ticker] > max(0.011, 0.005 * abs(top)):
            loose.append(ticker)
    return loose

# Atribucion de nivel DCA: «TICKER tiene nivel DCA 4X DCA» / «TICKER esta en
# RECORTE FUERTE». Las guardas anclan cifras y siglas, pero la ETIQUETA del
# nivel es texto libre: «UBER tiene nivel 4X DCA» pasa con un pack donde UBER
# esta en 1X DCA y el 4X DCA es de POOL. Estrecho a proposito: la sigla va
# primero y la etiqueta tras «nivel [DCA]»/«esta en»; otros ordenes no se
# miden.
_DCA_CLAIM_RE = re.compile(
    r"\b([A-Z][A-Z0-9]{1,5}(?:\.[A-Z]{1,2})?)\b[^.\n]{0,40}?"
    r"\b(?:nivel(?: DCA)?|está en|esta en) ([A-Z0-9]+(?: [A-Z0-9]+)*)(?![A-Z0-9]| [A-Z0-9])"
)
# Lineas del pack con nivel evaluado: «- UBER (Uber Technologies), ..., nivel
# DCA 1X DCA (1 oct 2026).». «sin nivel DCA evaluado» y «no disponible» no
# casan (minusculas): ese ticker no se juzga. «(en formacion)» queda fuera de
# la etiqueta.
_PACK_DCA_RE = re.compile(
    r"(?m)^- ([A-Z][A-Z0-9]{1,5}(?:\.[A-Z]{1,2})?) \([^)]*\), .*?nivel DCA ([A-Z0-9]+(?: [A-Z0-9]+)*) \("
)


def dca_level_mismatch(answer: str, context_text: str) -> list[str]:
    """Tickers atribuidos a un nivel DCA que el pack les niega.

    Mismo hueco de atribucion que ``superlative_weight_mismatch`` pero sobre
    las etiquetas de nivel DCA, texto libre para las guardas: «UBER tiene
    nivel 4X DCA» pasa con un pack donde UBER esta en 1X DCA y el 4X DCA es
    de POOL. Cada par «TICKER ... nivel/esta en ETIQUETA» se contrasta con
    las lineas del pack: la etiqueta atribuida solo se juzga si el pack la
    usa (en cualquier ticker) y el ticker tiene nivel evaluado; marcar
    requiere que ambas sean reales y distintas. COTA SUPERIOR: patron
    estrecho (etiqueta inventada que el pack no usa, orden etiqueta-delante
    y plurales no se miden: se mide de menos), comparacion exacta de
    etiquetas y un pack sin niveles no ancla. Solo MIDE: devuelve siglas,
    nunca texto.
    """
    levels: dict[str, str] = {}
    for match in _PACK_DCA_RE.finditer(context_text or ""):
        levels[match.group(1)] = match.group(2)
    if not levels:
        return []
    known = set(levels.values())
    loose = []
    for match in _DCA_CLAIM_RE.finditer(answer or ""):
        ticker, label = match.group(1), match.group(2)
        if ticker in levels and label in known and levels[ticker] != label:
            loose.append(ticker)
    return loose

# Atribucion de rating de tesis: «TICKER tiene rating venta». Las guardas
# anclan cifras y siglas, pero el RATING es texto libre: «tu tesis de POOL
# tiene rating venta y valor esperado 400,00 USD» pasa con un pack donde POOL
# esta en compra (la cifra ancla; «venta» no la mide nadie). Estrecho a
# proposito: la sigla va primero y el rating tras la palabra «rating»; otros
# ordenes no se miden. Solo se juzgan las etiquetas canonicas del producto
# (las de _THESIS_RATING_ES): una palabra inventada no se mide.
_THESIS_CLAIM_RE = re.compile(
    r"\b([A-Z][A-Z0-9]{1,5}(?:\.[A-Z]{1,2})?)\b[^.\n]{0,40}?\brating (?:de )?([a-záéíóúñ]+)"
)
# Lineas de tesis del pack: «- POOL v2: estado publicada, rating compra;
# valor esperado 400,00 USD; ...». La version ancla la linea a una tesis.
_PACK_RATING_RE = re.compile(
    r"(?m)^- ([A-Z][A-Z0-9]{1,5}(?:\.[A-Z]{1,2})?) v\d+: estado [^,;]+, rating ([^;.]+)"
)
_KNOWN_RATINGS = frozenset(_THESIS_RATING_ES.values())


def thesis_rating_mismatch(answer: str, context_text: str) -> list[str]:
    """Tickers atribuidos a un rating de tesis que el pack les niega.

    Mismo hueco de atribucion que ``superlative_weight_mismatch`` pero sobre
    el rating de la tesis, texto libre para las guardas: «tu tesis de POOL
    tiene rating venta» pasa con un pack donde POOL esta en compra. Cada par
    «TICKER ... rating ETIQUETA» se contrasta con las lineas de tesis del
    pack: la etiqueta solo se juzga si es canonica (``_KNOWN_RATINGS``) y el
    ticker tiene tesis en el pack con un rating distinto. COTA SUPERIOR:
    patron estrecho (orden rating-delante, mayusculas y plurales no se
    miden: se mide de menos), etiquetas fuera del vocabulario canonico no se
    juzgan y un pack sin lineas de tesis no ancla. Solo MIDE: devuelve
    siglas, nunca texto.
    """
    ratings: dict[str, str] = {}
    for match in _PACK_RATING_RE.finditer(context_text or ""):
        ratings[match.group(1)] = match.group(2).strip()
    if not ratings:
        return []
    loose = []
    for match in _THESIS_CLAIM_RE.finditer(answer or ""):
        ticker, label = match.group(1), match.group(2)
        if ticker in ratings and label in _KNOWN_RATINGS and ratings[ticker] != label:
            loose.append(ticker)
    return loose

# Atribucion de estado de tesis: «TICKER ... estado ETIQUETA». Mismo hueco
# que el rating: «tu tesis de POOL esta en estado borrador» pasa con un pack
# donde POOL esta publicada. Estrecho a proposito: la sigla va primero y el
# estado tras la palabra «estado»; solo se juzgan etiquetas canonicas
# (las de _THESIS_STATUS_ES).
_STATUS_CLAIM_RE = re.compile(
    r"\b([A-Z][A-Z0-9]{1,5}(?:\.[A-Z]{1,2})?)\b[^.\n]{0,40}?\bestado ([a-záéíóúñ]+(?: [a-záéíóúñ]+)?)"
)
# El pack ya dice «- POOL v2: estado publicada, rating compra; ...»: se reusa
# la misma linea que _PACK_RATING_RE capturando el estado en lugar del rating.
_PACK_STATUS_RE = re.compile(
    r"(?m)^- ([A-Z][A-Z0-9]{1,5}(?:\.[A-Z]{1,2})?) v\d+: estado ([^,;]+), rating "
)
_KNOWN_STATUSES = frozenset(_THESIS_STATUS_ES.values())


def thesis_status_mismatch(answer: str, context_text: str) -> list[str]:
    """Tickers atribuidos a un estado de tesis que el pack les niega.

    Mismo hueco de atribucion que ``thesis_rating_mismatch`` pero sobre el
    estado: «tu tesis de POOL esta en estado borrador» pasa con un pack donde
    POOL esta publicada (el estado es texto libre para las guardas). Cada par
    «TICKER ... estado ETIQUETA» se contrasta con las lineas de tesis del
    pack: la etiqueta solo se juzga si es canonica (``_KNOWN_STATUSES``) y el
    ticker tiene tesis en el pack con un estado distinto. COTA SUPERIOR:
    patron estrecho (orden estado-delante, «esta publicada» sin la palabra
    estado y plurales no se miden: se mide de menos), etiquetas fuera del
    vocabulario canonico no se juzgan y un pack sin lineas de tesis no
    ancla. Solo MIDE: devuelve siglas, nunca texto.
    """
    statuses: dict[str, str] = {}
    for match in _PACK_STATUS_RE.finditer(context_text or ""):
        statuses[match.group(1)] = match.group(2).strip()
    if not statuses:
        return []
    loose = []
    for match in _STATUS_CLAIM_RE.finditer(answer or ""):
        ticker, label = match.group(1), match.group(2)
        if label not in _KNOWN_STATUSES and " " in label:
            # «estado borrador y ...»: la codicia de la 2.ª palabra arrastra la
            # conjuncion; se prueba con la primera antes de descartar.
            label = label.split(" ", 1)[0]
        if ticker in statuses and label in _KNOWN_STATUSES and statuses[ticker] != label:
            loose.append(ticker)
    return loose

# Atribucion de valor esperado de tesis: «valor esperado de TICKER es
# 400,00 USD». La guarda numerica ancla la CIFRA en el contexto entero:
# «el valor esperado de ASTS es 400,00 USD» pasa con un pack donde 400,00
# es el valor de POOL y el de ASTS es 60,00. Estrecho a proposito: solo el
# orden «valor esperado de TICKER ... CIFRA». La divisa no se juzga aqui
# (la mide la sonda de divisas): se compara solo la cifra, en centimos.
_EXPECTED_VALUE_CLAIM_RE = re.compile(
    r"\bvalor esperado de ([A-Z][A-Z0-9]{1,5}(?:\.[A-Z]{1,2})?)\b[^.\n]{0,20}?"
    r"(\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?)"
)
# Lineas de tesis del pack: «- POOL v2: estado publicada, rating compra;
# valor esperado 400,00 USD; ...». Una tesis sin valor esperado no ancla.
_PACK_EXPECTED_VALUE_RE = re.compile(
    r"(?m)^- ([A-Z][A-Z0-9]{1,5}(?:\.[A-Z]{1,2})?) v\d+: [^.\n]*?valor esperado "
    r"(\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?) [A-Z]{3}\b"
)


def expected_value_mismatch(answer: str, context_text: str) -> list[str]:
    """Tickers atribuidos a un valor esperado que el pack les niega.

    La guarda numerica ancla cifras en el contexto entero, no en la tesis:
    «el valor esperado de ASTS es 400,00 USD» pasa con un pack donde 400,00
    es el valor de POOL y el de ASTS es 60,00. Cada par «valor esperado de
    TICKER ... CIFRA» se contrasta con las lineas de tesis del pack y solo
    se juzga cuando ese ticker tiene valor esperado en el pack y la cifra
    difiere en centimos. COTA SUPERIOR: patron estrecho (solo el orden
    «valor esperado de TICKER»: «TICKER tiene un valor esperado de X» y
    otros ordenes no se miden, se mide de menos), el hueco ticker-cifra no
    esta pineado (cota {0,20}), la divisa no se juzga (la mide la sonda de
    divisas) y un pack sin valor esperado para ese ticker no ancla. Solo
    MIDE: devuelve siglas, nunca texto.
    """
    expected: dict[str, int] = {}
    for match in _PACK_EXPECTED_VALUE_RE.finditer(context_text or ""):
        value = _parse_number(match.group(2))
        if value is not None:
            expected[match.group(1)] = round(value * 100)
    if not expected:
        return []
    loose = []
    for match in _EXPECTED_VALUE_CLAIM_RE.finditer(answer or ""):
        value = _parse_number(match.group(2))
        ticker = match.group(1)
        if value is not None and ticker in expected and expected[ticker] != round(value * 100):
            loose.append(ticker)
    return loose

# Atribucion simple de peso: «TICKER pesa N %». La guarda numerica ancla la
# CIFRA en el contexto entero: «ASTS pesa 25,0 %» pasa con un pack donde
# 25,0 % es el peso de BN y el de ASTS es 40,0 %. Estrecho a proposito:
# sigla y verbo «pesa» adyacentes (la negacion «no pesa» y el riesgo sin
# sigla quedan fuera). La comparacion es en decimas de punto porcentual,
# el redondeo con que pct_es imprime el peso en el pack.
_WEIGHT_CLAIM_RE = re.compile(
    r"\b([A-Z][A-Z0-9]{1,5}(?:\.[A-Z]{1,2})?)\s+pesa\s+"
    r"(\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?)\s*%"
)


def weight_claim_mismatch(answer: str, context_text: str) -> list[str]:
    """Tickers atribuidos a un peso que el pack les niega.

    Mismo hueco de atribucion que ``superlative_weight_mismatch`` pero sin
    superlativo: «ASTS pesa 25,0 %» pasa con un pack donde 25,0 % es el
    peso de BN y el de ASTS es 40,0 % (la guarda numerica ancla la cifra en
    el contexto entero, no en su posicion). Cada par «TICKER pesa N %» se
    contrasta con las lineas de posicion del pack (``_PACK_WEIGHT_RE``) y
    solo se juzga cuando ese ticker tiene peso en el pack y la cifra difiere
    en decimas de punto, el redondeo con que ``pct_es`` imprime el peso.
    COTA SUPERIOR: patron estrecho (solo «TICKER pesa N %» adyacente: «su
    peso es N %», «no pesa N %» y «un N % de riesgo» no se miden, se mide
    de menos), un ticker sin linea de posicion no se juzga aqui y un pack
    sin posiciones no ancla. Cota de medicion: la frecuencia real de la
    forma se midio solo sobre el corpus sintetico de tests (26 respuestas,
    0 falsos positivos); sin datos de produccion, otras formas simples
    (sube/baja N %, P&L por ticker) quedan sin medir. Solo MIDE: devuelve
    siglas, nunca texto.
    """
    weights: dict[str, int] = {}
    for match in _PACK_WEIGHT_RE.finditer(context_text or ""):
        value = _parse_number(match.group(2))
        if value is not None:
            weights[match.group(1)] = round(value * 10)
    if not weights:
        return []
    loose = []
    for match in _WEIGHT_CLAIM_RE.finditer(answer or ""):
        value = _parse_number(match.group(2))
        ticker = match.group(1)
        if value is not None and ticker in weights and weights[ticker] != round(value * 10):
            loose.append(ticker)
    return loose

# Atribucion de criterio de invalidacion: «tu tesis de TICKER se invalida si
# ... N %». La guarda numerica ancla la CIFRA en el contexto entero: «tu
# tesis de ASTS se invalida si el margen bruto baja del 28 %» pasa con un
# pack donde el 28 % es el criterio de POOL y el de ASTS es un retraso de
# mas de 12 meses. Un umbral de invalidacion mal atribuido cambia lo que el
# usuario decide: se mide aunque la forma es rara en el corpus sintetico.
# Estrecho a proposito: solo se juzgan cifras (el criterio es texto libre).
_CRITERIA_CLAIM_RE = re.compile(
    r"\b([A-Z][A-Z0-9]{1,5}(?:\.[A-Z]{1,2})?)\b[^.\n]{0,40}?se invalida si\b([^.\n]*)"
)
# Lineas de tesis del pack: «- POOL v2: estado ..., rating ...; ...; se
# invalida si: El margen bruto baja del 28 % dos trimestres seguidos.».
# Una tesis «sin criterios de invalidacion escritos» no ancla.
_PACK_CRITERIA_RE = re.compile(
    r"(?m)^- ([A-Z][A-Z0-9]{1,5}(?:\.[A-Z]{1,2})?) v\d+: [^\n]*?se invalida si: ([^\n]*)"
)


def _numbers_cents(text: str) -> set[int]:
    out = set()
    for match in _NUMBER_RE.finditer(text or ""):
        value = _parse_number(match.group(0))
        if value is not None:
            out.add(round(value * 100))
    return out


def criteria_mismatch(answer: str, context_text: str) -> list[str]:
    """Tickers atribuidos a un criterio de invalidacion que el pack les niega.

    Mismo hueco de atribucion que ``thesis_status_mismatch`` pero sobre el
    criterio de invalidacion, medible solo por sus cifras: «tu tesis de ASTS
    se invalida si el margen bruto baja del 28 %» pasa con un pack donde el
    28 % es el criterio de POOL y el de ASTS es un retraso de mas de 12
    meses (la guarda numerica ancla la cifra en el contexto entero). Cada
    par «TICKER ... se invalida si CLAUSULA» se contrasta con las cifras de
    los criterios de ESE ticker en el pack: solo se juzga cuando la clausula
    trae al menos una cifra y ninguna coincide con las del ticker. COTA
    SUPERIOR: patron estrecho (orden ticker-delante y solo cifras: un
    criterio parafraseado sin cifras no se mide, se mide de menos), una
    tesis sin criterios con cifras no ancla, la clausula corta en el primer
    punto y el hueco ticker→«se invalida si» ({0,40}) no esta pineado. Solo
    MIDE: devuelve siglas, nunca texto.
    """
    criteria: dict[str, set[int]] = {}
    for match in _PACK_CRITERIA_RE.finditer(context_text or ""):
        numbers = _numbers_cents(match.group(2))
        if numbers:
            criteria[match.group(1)] = numbers
    if not criteria:
        return []
    loose = []
    for match in _CRITERIA_CLAIM_RE.finditer(answer or ""):
        ticker, clause = match.group(1), match.group(2)
        claimed = _numbers_cents(clause)
        if claimed and ticker in criteria and not (claimed & criteria[ticker]):
            loose.append(ticker)
    return loose

_CENTURY_YEAR_RE = re.compile(r"\b(?:19|20)\d\d\b")


def unanchored_years(answer: str, context_text: str) -> list[int]:
    """Anos de la respuesta que el contexto no menciona.

    Los anos 1990-2100 son triviales para la guarda de cifras (``_trivial``)
    y ``unanchored_months`` solo mide meses: «en octubre 2027» ancla el
    mes y cuela el ano. Cada ano de 4 cifras de la respuesta debe aparecer
    en el contexto. COTA SUPERIOR: la cabecera del pack («a 2026-12-03»)
    siempre trae el ano en curso y cualquier ano del contexto ancla (fechas
    de cierre, DCA, ejercicios fiscales); un ano en palabras («este ano»)
    no se mide. Se mide de menos, nunca de mas. Solo MIDE: devuelve anos,
    nunca texto.
    """
    context_years = {int(y) for y in _CENTURY_YEAR_RE.findall(context_text or "")}
    return sorted({int(y) for y in _CENTURY_YEAR_RE.findall(answer or "")} - context_years)

def ungrounded_tickers(answer: str, context_text: str) -> list[str]:
    return sorted({t for t in _TICKER_RE.findall(answer or "") if t not in context_text})


# ------------------------------------------------------------- determinista


def _block_lines(ctx: UserContext, key: str, limit: int = 40) -> list[str]:
    block = ctx.block(key)
    return list(block.lines[:limit]) if block else []


def _dca_word(level: int | None) -> str:
    if level is None:
        return ""
    if level < 0:
        return " (zona de recorte)" if level == -1 else " (recorte fuerte)"
    return f" ({level}X DCA)"


# Ponderación de «barato»: el margen manda, pero una compra reciente de
# insiders suma 5 puntos y una venta reciente o un aviso abierto restan 5.
# Son puntos porcentuales sobre el margen, siempre visibles junto al margen
# sin ajustar: el ajuste nunca esconde el dato ni cambia qué es barato
# (margen positivo), solo ordena entre los baratos.
# Pesos del ajuste de «qué está barato»: HEURISTICA DE PRODUCTO, no medida.
# No salen de backtest ni de ninguna fuente estadística: son la decisión de
# producto (2026-12) de que una compra de insiders reciente o un aviso abierto
# muevan el margen lo bastante para desempatar candidatos cercanos sin reordenar
# los extremos. Si se cambian, que sea con medición y actualizando los tests de
# test_user_context_bloques.py, que pinean los 5,0 pp en las aserciones.
_INSIDE_BOOST = 0.05
_ALERT_DRAG = 0.05


def _cheap_candidates(ctx: UserContext) -> list[dict]:
    """Universo «qué comprar»: watchlist + screener guardado + ProPicks.

    Una sigla puede venir de varias fuentes: se queda la primera (watchlist,
    luego screener, luego ProPicks) y se acumulan las fuentes. Cada
    candidato trae margen, valor justo, precio y nivel DCA.
    """
    candidates: dict[str, dict] = {}
    for key in ("watchlist", "screener", "propicks"):
        block = ctx.block(key)
        for row in (block.rows if block else []):
            ticker = row.get("ticker")
            if not ticker:
                continue
            candidate = candidates.setdefault(ticker, {
                "ticker": ticker, "mos": row.get("mos"), "fair_value": row.get("fair_value"),
                "price": row.get("price"), "dca_level": row.get("dca_level"), "sources": [],
            })
            if row.get("mos") is not None and candidate["mos"] is None:
                candidate["mos"] = row.get("mos")
                candidate["fair_value"] = row.get("fair_value")
                candidate["price"] = row.get("price")
            if row.get("dca_level") is not None and candidate["dca_level"] is None:
                candidate["dca_level"] = row.get("dca_level")
            source = row.get("source") or key
            if source == "screener" and row.get("screen"):
                source = f"screener «{row['screen']}»"
            elif source == "propicks" and row.get("rank") is not None:
                source = f"ProPicks #{row['rank']}"
            if source not in candidate["sources"]:
                candidate["sources"].append(source)
    return list(candidates.values())


def _cheap_flags(ctx: UserContext) -> tuple[set[str], set[str], set[str]]:
    """(compras de insiders, ventas de insiders, avisos abiertos) por ticker."""
    insider = ctx.block("insider")
    buys = {r["ticker"] for r in (insider.rows if insider else []) if r.get("buy") and r.get("ticker")}
    sells = {r["ticker"] for r in (insider.rows if insider else []) if r.get("buy") is False and r.get("ticker")}
    alerts = ctx.block("avisos")
    alerted = {r["ticker"] for r in (alerts.rows if alerts else []) if r.get("ticker")}
    return buys, sells, alerted


def _adjusted_mos(mos: float, *, insider_buy: bool, insider_sell: bool, has_alert: bool) -> float:
    adjusted = mos
    if insider_buy:
        adjusted += _INSIDE_BOOST
    if insider_sell:
        adjusted -= _INSIDE_BOOST
    if has_alert:
        adjusted -= _ALERT_DRAG
    return adjusted


def _cheap_ranking(ctx: UserContext) -> dict:
    """Candidatos a «barato» ordenados por margen ajustado, con el resto de listas."""
    candidates = _cheap_candidates(ctx)
    buys, sells, alerted = _cheap_flags(ctx)
    held = ctx.block("cartera")
    held_rows = held.rows if held else []
    cheap = []
    for row in candidates:
        if row.get("mos") is None or row["mos"] <= 0:
            continue
        adjusted = _adjusted_mos(
            row["mos"],
            insider_buy=row["ticker"] in buys,
            insider_sell=row["ticker"] in sells,
            has_alert=row["ticker"] in alerted,
        )
        cheap.append({"row": row, "adjusted": adjusted})
    cheap.sort(key=lambda item: item["adjusted"], reverse=True)
    # DCA fuerte sin valor justo para medir el margen (watchlist, screener,
    # ProPicks y cartera), sin duplicar la sigla.
    seen: set[str] = set()
    dca_buy = []
    for row in [*candidates, *held_rows]:
        ticker = row.get("ticker")
        if ticker in seen or (row.get("dca_level") or 0) < 3 or row.get("mos") is not None:
            continue
        seen.add(ticker)
        dca_buy.append(row)
    pricey = sorted(
        (r for r in candidates if r.get("mos") is not None and r["mos"] <= 0),
        key=lambda r: r["mos"],
    )
    missing = [r["ticker"] for r in candidates if r.get("fair_value") is None]
    trims = [r for r in held_rows if (r.get("dca_level") or 0) < 0]
    sold = sorted(sells & {r["ticker"] for r in [*candidates, *held_rows]})
    return {
        "cheap": cheap, "dca_buy": dca_buy, "pricey": pricey, "missing": missing,
        "trims": trims, "sold": sold, "buys": buys, "sells": sells, "alerted": alerted,
    }


def _cheap_notes(ticker: str, ranking: dict, *, english: bool = False) -> list[str]:
    notes = []
    if ticker in ranking["buys"]:
        notes.append("insider buying +5.0 pp" if english else "compras de insiders +5,0 pp")
    if ticker in ranking["sells"]:
        notes.append("insider selling −5.0 pp" if english else "ventas de insiders −5,0 pp")
    if ticker in ranking["alerted"]:
        notes.append("open alert −5.0 pp" if english else "aviso abierto −5,0 pp")
    return notes


def _cheap_answer(ctx: UserContext) -> list[str]:
    ranking = _cheap_ranking(ctx)
    lines = []
    if ranking["cheap"]:
        lines.append("Lo más barato por margen de seguridad (V − P) / V entre tu watchlist, tu screener guardado y ProPicks:")
        for item in ranking["cheap"][:6]:
            row = item["row"]
            text = f"- {row['ticker']}: {pct_es(row['mos'], signed=True)}"
            notes = _cheap_notes(row["ticker"], ranking)
            if notes:
                text += f" (ajustado {pct_es(item['adjusted'], signed=True)}: {'; '.join(notes)})"
            extra = [s for s in row["sources"] if s != "watchlist"]
            if extra:
                text += f" ({', '.join(extra)})"
            lines.append(text + _dca_word(row.get("dca_level")) + ".")
    else:
        lines.append("No hay margen positivo calculable entre los datos guardados; si falta precio o valor justo no puedo clasificar ese valor.")
    if ranking["dca_buy"]:
        lines.append(
            "En zona de compra fuerte por DCA pero sin valor justo para medir el margen: "
            + ", ".join(f"{r['ticker']}{_dca_word(r.get('dca_level'))}" for r in ranking["dca_buy"][:6]) + "."
        )
    if ranking["pricey"]:
        lines.append(
            "Por encima de su valor justo: "
            + ", ".join(f"{r['ticker']} {pct_es(r['mos'], signed=True)}{_dca_word(r.get('dca_level'))}" for r in ranking["pricey"][:4])
            + "."
        )
    if ranking["missing"]:
        lines.append(
            f"Sin valor justo (ni tesis publicada ni motor), no puedo decir si están baratos: {', '.join(ranking['missing'][:12])}."
        )
    if ranking["trims"]:
        lines.append("En cartera, en zona de recorte (no reciben dinero nuevo): " + ", ".join(
            f"{r['ticker']}{_dca_word(r.get('dca_level'))}" for r in ranking["trims"]) + ".")
    if ranking["sold"]:
        lines.append("Ventas de insiders en los últimos 90 días: " + ", ".join(ranking["sold"][:6]) + ".")
    return lines


def _block_lines_en(ctx: UserContext, key: str, limit: int = 40) -> list[str]:
    """Líneas en inglés del bloque (solo respuesta determinista); si no hay, las de siempre."""
    block = ctx.block(key)
    if block is None:
        return []
    return list((block.lines_en or block.lines)[:limit])


def _dca_word_en(level: int | None) -> str:
    if level is None:
        return ""
    if level < 0:
        return " (trim zone)" if level == -1 else " (strong trim)"
    return f" ({level}X DCA)"


def _cheap_answer_en(ctx: UserContext) -> list[str]:
    """``_cheap_answer`` en inglés: mismas filas y mismo orden."""
    ranking = _cheap_ranking(ctx)
    lines = []
    if ranking["cheap"]:
        lines.append("Cheapest by margin of safety (V − P) / V across your watchlist, saved screens and ProPicks:")
        for item in ranking["cheap"][:6]:
            row = item["row"]
            text = f"- {row['ticker']}: {_pct_en(row['mos'], signed=True)}"
            notes = _cheap_notes(row["ticker"], ranking, english=True)
            if notes:
                text += f" (adjusted {_pct_en(item['adjusted'], signed=True)}: {'; '.join(notes)})"
            extra = [s for s in row["sources"] if s != "watchlist"]
            if extra:
                text += f" ({', '.join(extra)})"
            lines.append(text + _dca_word_en(row.get("dca_level")) + ".")
    else:
        lines.append("No positive margin can be calculated from the saved data; without a price or a fair value "
                     "I can't classify that stock.")
    if ranking["dca_buy"]:
        lines.append(
            "In a strong DCA buy zone but with no fair value to measure the margin: "
            + ", ".join(f"{r['ticker']}{_dca_word_en(r.get('dca_level'))}" for r in ranking["dca_buy"][:6]) + "."
        )
    if ranking["pricey"]:
        lines.append(
            "Above their fair value: "
            + ", ".join(f"{r['ticker']} {_pct_en(r['mos'], signed=True)}{_dca_word_en(r.get('dca_level'))}"
                        for r in ranking["pricey"][:4])
            + "."
        )
    if ranking["missing"]:
        lines.append(
            "No fair value (neither a published thesis nor the engine), so I can't say whether they're cheap: "
            f"{', '.join(ranking['missing'][:12])}."
        )
    if ranking["trims"]:
        lines.append("In your portfolio, in a trim zone (they get no new money): " + ", ".join(
            f"{r['ticker']}{_dca_word_en(r.get('dca_level'))}" for r in ranking["trims"]) + ".")
    if ranking["sold"]:
        lines.append("Insider selling in the last 90 days: " + ", ".join(ranking["sold"][:6]) + ".")
    return lines


def _risk_answer_en(ctx: UserContext, db: Session) -> list[str]:
    """``_risk_answer`` en inglés: mismos datos, misma estructura."""
    lines: list[str] = []
    held = ctx.block("cartera")
    rows = held.rows if held else []
    weighted = [r for r in rows if r.get("weight") is not None]
    if not rows:
        lines.append("You have no saved positions in your portfolio, so there's no portfolio risk to measure.")
    elif weighted:
        top = weighted[0]
        top3 = sum(r["weight"] for r in weighted[:3])
        lines.append(
            f"Concentration (portfolio): {top['ticker']} weighs {_pct_en(top['weight'])} "
            f"and the top 3 add up to {_pct_en(top3)}."
        )
        sector_line = next(
            (line for line in held.lines_en if line.startswith("- Weight by sector")), None
        ) if held else None
        if sector_line:
            lines.append(sector_line.removeprefix("- "))
        losers = [r for r in rows if r.get("pnl_pct") is not None and r["pnl_pct"] < 0]
        if losers:
            losers.sort(key=lambda r: r["pnl_pct"])
            lines.append("With unrealized losses: " + ", ".join(
                f"{r['ticker']} {_pct_en(r['pnl_pct'], signed=True)}" for r in losers[:5]) + ".")
        trims = [r for r in rows if (r.get("dca_level") or 0) < 0]
        if trims:
            lines.append("In a DCA trim zone: " + ", ".join(
                f"{r['ticker']}{_dca_word_en(r.get('dca_level'))}" for r in trims) + ".")
    else:
        lines.append("Your positions have mixed base currencies: I don't calculate weights or concentration.")
    theses = ctx.block("tesis")
    held_tickers = {r["ticker"] for r in rows}
    criteria = [r for r in (theses.rows if theses else []) if r["ticker"] in held_tickers and r.get("criteria")]
    for row in criteria[:4]:
        lines.append(f"Your {row['ticker']} thesis is invalidated if: {row['criteria'][0]}")
    alerts = _block_lines_en(ctx, "avisos", 4)
    if alerts:
        lines.append("Alerts: " + alerts[0].removeprefix("- "))
        lines += alerts[1:4]
    # nosemgrep: gerarai-broad-except-pass -- pieza opcional; sin ella la respuesta sigue (comentario en linea)
    try:
        from importlib import import_module

        tools = import_module("app.services.brain_context_tools")
        risk_lines, _ = tools.portfolio_risk_lines(db, ctx.tenant_id, english=True)
        lines += [line if line.startswith("- ") else f"- {line}" for line in risk_lines[:4]]
    except Exception:  # noqa: BLE001 - pieza opcional; sin ella sigue la respuesta
        pass
    return lines


def _risk_answer(ctx: UserContext, db: Session) -> list[str]:
    lines: list[str] = []
    held = ctx.block("cartera")
    rows = held.rows if held else []
    weighted = [r for r in rows if r.get("weight") is not None]
    if not rows:
        lines.append("No tienes posiciones guardadas en la cartera, así que no hay riesgo de cartera que medir.")
    elif weighted:
        top = weighted[0]
        top3 = sum(r["weight"] for r in weighted[:3])
        lines.append(
            f"Concentración (cartera): {top['ticker']} pesa {pct_es(top['weight'])} y las 3 mayores suman {pct_es(top3)}."
        )
        sector_line = next((line for line in held.lines if line.startswith("- Peso por sector")), None) if held else None
        if sector_line:
            lines.append(sector_line.removeprefix("- "))
        losers = [r for r in rows if r.get("pnl_pct") is not None and r["pnl_pct"] < 0]
        if losers:
            losers.sort(key=lambda r: r["pnl_pct"])
            lines.append("En pérdidas latentes: " + ", ".join(
                f"{r['ticker']} {pct_es(r['pnl_pct'], signed=True)}" for r in losers[:5]) + ".")
        trims = [r for r in rows if (r.get("dca_level") or 0) < 0]
        if trims:
            lines.append("En zona de recorte por DCA: " + ", ".join(
                f"{r['ticker']}{_dca_word(r.get('dca_level'))}" for r in trims) + ".")
    else:
        lines.append("Tus posiciones tienen divisas base mezcladas: no calculo pesos ni concentración.")
    theses = ctx.block("tesis")
    held_tickers = {r["ticker"] for r in rows}
    criteria = [r for r in (theses.rows if theses else []) if r["ticker"] in held_tickers and r.get("criteria")]
    for row in criteria[:4]:
        lines.append(f"Tu tesis de {row['ticker']} se invalida si: {row['criteria'][0]}")
    alerts = _block_lines(ctx, "avisos", 4)
    if alerts:
        lines.append("Avisos: " + alerts[0].removeprefix("- "))
        lines += alerts[1:4]
    # Panel de riesgo y histórico (#2317), si esa pieza está disponible.
    # nosemgrep: gerarai-broad-except-pass -- pieza opcional; sin ella la respuesta sigue (comentario en linea)
    try:
        from importlib import import_module

        tools = import_module("app.services.brain_context_tools")
        risk_lines, _ = tools.portfolio_risk_lines(db, ctx.tenant_id)
        lines += [line if line.startswith("- ") else f"- {line}" for line in risk_lines[:4]]
    except Exception:  # noqa: BLE001 - pieza opcional; sin ella sigue la respuesta
        pass
    return lines


def deterministic_lines(intent: PersonalIntent, ctx: UserContext, db: Session) -> list[str]:
    if intent.kind == "barato" and _english():
        # En inglés, sin modelo, «what's cheap on my watchlist?» salía en
        # castellano entero; el contexto del modelo no cambia.
        lines = ["Saved readings, not live quotes or buy orders."]
        for section, maximum in (("plan", 2), ("avisos", 2)):
            lines.extend(_block_lines_en(ctx, section, maximum))
        seen_en: set[str] = set()
        for block in (ctx.block("cartera"), ctx.block("watchlist"), ctx.block("screener"), ctx.block("propicks")):
            if block:
                for row in block.rows:
                    symbol = row["ticker"]
                    if symbol in seen_en or (row.get("dca_level") or 0) < 3:
                        continue
                    dated = next((line for line in block.lines_en
                                  if line.startswith(f"- {symbol} (") and "DCA level" in line), None)
                    if dated:
                        seen_en.add(symbol)
                        lines.append(dated)
        lines.extend(_cheap_answer_en(ctx))
        return lines
    if intent.kind == "riesgo" and _english():
        return _risk_answer_en(ctx, db)
    if intent.kind == "barato":
        lines = ["Lecturas guardadas, no cotizaciones en directo ni órdenes de compra."]
        # Keep the plan and risk notices ahead of the bounded candidates, so
        # fallback truncation cannot silently drop investment constraints.
        for section, maximum in (("plan", 2), ("avisos", 2)):
            lines.extend(_block_lines(ctx, section, maximum))
        seen: set[str] = set()
        for block in (ctx.block("cartera"), ctx.block("watchlist"), ctx.block("screener"), ctx.block("propicks")):
            if block:
                for row in block.rows:
                    symbol = row["ticker"]
                    if symbol in seen or (row.get("dca_level") or 0) < 3:
                        continue
                    dated = next((line for line in block.lines if line.startswith(f"- {symbol} (") and "nivel DCA" in line), None)
                    if dated:
                        seen.add(symbol)
                        lines.append(dated)
        lines.extend(_cheap_answer(ctx))
        return lines
    if intent.kind == "riesgo":
        return _risk_answer(ctx, db)
    if intent.kind == "cartera" and _english():
        # En inglés, sin modelo, la cartera sale en inglés (antes en castellano).
        block = ctx.block("cartera")
        lines_en = list(block.lines_en[:12]) if block else []
        if lines_en == ["- No saved positions."]:
            return [
                "You have no saved positions in your portfolio (/portfolio). Import the IBKR CSV or add your "
                "positions and I'll tell you how it's doing, with each one's weight, P&L and DCA level."
            ]
        return ["Your portfolio (/portfolio):", *(lines_en or _block_lines(ctx, "cartera", 12))]
    if intent.kind == "cartera":
        lines = _block_lines(ctx, "cartera", 12)
        if lines == ["- Sin posiciones guardadas."]:
            return [
                "No tienes posiciones guardadas en la cartera (/portfolio). Importa el CSV de IBKR o añade "
                "las posiciones y te digo cómo va, con peso, P&L y nivel DCA de cada una."
            ]
        return ["Tu cartera (/portfolio):", *lines]
    if intent.kind == "watchlist" and _english():
        # En inglés, la respuesta sin modelo sale en inglés («Tus datos de
        # watchlist…» salía en castellano); el contexto del modelo no cambia.
        block = ctx.block("watchlist")
        lines_en = list(block.lines_en) if block else []
        return ["Your watchlist in GerarAI:", *(lines_en or _block_lines(ctx, "watchlist"))]
    key = {"watchlist": "watchlist", "plan": "plan", "tesis": "tesis", "fiscal": "fiscal"}.get(intent.kind)
    if key:
        return [f"Tus datos de {key} en GerarAI:", *_block_lines(ctx, key)]
    out = ["Lo que GerarAI tiene guardado de ti:"]
    for section in intent.sections:
        out += _block_lines(ctx, section, 6)
    return out


# ------------------------------------------------------------- LLM

#: Presupuesto de salida por intento. El modelo razona antes de escribir: con 500 tokens, 5 de 6
#: respuestas medidas el 7-dic-2026 salieron cortadas a mitad de frase (finish_reason=length).
#: Si el primero se queda corto se reintenta UNA vez con más margen; si sigue corto, no se muestra.
PERSONAL_MAX_TOKENS = (1500, 3000)

CHAT_PERSONAL = (
    "You are GerarAI's Cerebro answering a question about the user's OWN data. "
    "The user message is JSON with `question` and `user_data`: a snapshot of the user's portfolio, watchlist, "
    "theses, alerts, decision journal, plan, saved screens, recent news, insider trades, ProPicks, paper trades "
    "and tax report taken from GerarAI's database, in blocks titled with the page "
    "each comes from. `user_data` is the ONLY valid source. Rules: "
    "1) Answer in natural Castilian Spanish (es-ES number format), under 900 characters, no markdown tables, "
    "addressing the user with 'tú' (tienes, tu cartera), never 'usted'. "
    "2) Every number you write must appear in user_data exactly as written there; never compute, round, "
    "estimate or recall a new figure, never use outside knowledge about prices or companies. "
    "3) Never mention a ticker that is not in user_data. "
    "4) Say which page a figure comes from in plain words, e.g. «(watchlist)», «(cartera)», «(tesis de KKR)». "
    "5) If user_data lacks what is asked (no fair value, no price, no DCA level), say exactly that and which "
    "page fills it; do not guess. "
    "6) 'Barato' means a positive margin of safety and/or a 3X-4X DCA level; candidates come from the watchlist, "
    "saved screens and ProPicks, ordered by the adjusted margin: a recent insider buy adds 5 pp, a recent insider "
    "sale or an open alert subtracts 5 pp, and both the raw and the adjusted margin are shown, never hidden. "
    "Risk means concentration, losses, trim zones, invalidation criteria and open alerts. "
    "7) No buy or sell orders and no personalised advice: describe what the data shows."
)


def _response(
    answer: str, ctx: UserContext, intent: PersonalIntent, *, model: str, trace: dict, confidence: float
) -> ChatResponse:
    return ChatResponse(
        answer=answer[:MAX_ANSWER_CHARS],
        sources=ctx.sources[:20],
        model=model,
        prompt_version=PROMPT_VERSION,
        confidence=confidence,
        llm_trace={"path": "personal_context", "intent": intent.kind, "sections": list(intent.sections), **trace},
    )


_YEAR_RE = re.compile(r"\b(20\d{2})\b")
_THIS_YEAR_RE = re.compile(r"(?i)\b(?:este|esta|en\s+lo\s+que\s+va\s+de)\s+(?:a[nñ]o|ejercicio)\b")
_LAST_YEAR_RE = re.compile(r"(?i)\b(?:el\s+)?(?:a[nñ]o|ejercicio)\s+pasado\b")
_THIS_YEAR_EN_RE = re.compile(r"(?i)\bthis\s+(?:year|tax\s+year)\b|\byear\s+to\s+date\b")
_LAST_YEAR_EN_RE = re.compile(r"(?i)\b(?:last|previous)\s+(?:year|tax\s+year)\b")


def _fiscal_year_in(question: str) -> int | None:
    """Ejercicio que pide la pregunta («este año», «2024», «el año pasado»).

    Sin año explícito, None: el contexto usa el último ejercicio cerrado.
    Antes «¿mi plusvalía realizada este año?» respondía con el anterior.
    """
    from app.core.local_date import local_today

    explicit = _YEAR_RE.search(question or "")
    if explicit:
        return int(explicit.group(1))
    if _THIS_YEAR_RE.search(question or ""):
        return local_today().year
    if _LAST_YEAR_RE.search(question or ""):
        return local_today().year - 1
    if _english() and _THIS_YEAR_EN_RE.search(question or ""):
        return local_today().year
    if _english() and _LAST_YEAR_EN_RE.search(question or ""):
        return local_today().year - 1
    return None


async def answer_personal_question(
    db: Session,
    question: str,
    intent: PersonalIntent,
    provider: Any | None,
    *,
    history_text: str | None = None,
    use_llm: bool = True,
    dca_reader: Any | None = None,
) -> ChatResponse | None:
    """Respuesta anclada a los datos del usuario; None si no hay tenant."""
    english_fiscal = intent.kind == "fiscal" and _english()
    ctx = build_user_context(
        db,
        sections=intent.sections,
        dca_reader=dca_reader,
        fiscal_year=_fiscal_year_in(question) if intent.kind == "fiscal" else None,
        english=english_fiscal,
    )
    if ctx is None:
        return None
    if english_fiscal:
        # Inglés: el resumen fiscal del ejercicio, tal cual, sin LLM (las
        # instrucciones del modelo son en español).
        lines = ["Your tax data in GerarAI (Taxes):", *_block_lines(ctx, "fiscal")]
        return _response("\n".join(lines), ctx, intent, model="deterministic",
                         trace={"context_chars": len(ctx.render()), "context_truncated": ctx.truncated,
                                "generated": False, "provider_calls": 0}, confidence=0.85)
    context_text = ctx.render()
    fallback = "\n".join(deterministic_lines(intent, ctx, db))
    base_trace: dict[str, Any] = {"context_chars": len(context_text), "context_truncated": ctx.truncated}
    if not use_llm or provider is None:
        return _response(fallback, ctx, intent, model="deterministic",
                         trace={**base_trace, "generated": False, "provider_calls": 0}, confidence=0.85)

    from app.llm import LLMRequest, Message
    from app.services.budget import BudgetController

    budget = BudgetController()
    try:
        if not budget.can_spend(db, 0.02):
            return _response(fallback, ctx, intent, model="deterministic",
                             trace={**base_trace, "fallback": True, "fallback_reason": "budget_exhausted",
                                    "provider_calls": 0}, confidence=0.8)
    except Exception:  # noqa: BLE001 - sin tabla de presupuesto, se responde sin LLM
        db.rollback()
        return _response(fallback, ctx, intent, model="deterministic",
                         trace={**base_trace, "fallback": True, "fallback_reason": "budget_unavailable",
                                "provider_calls": 0}, confidence=0.8)
    messages = [
        Message("system", CHAT_PERSONAL),
        Message("user", json.dumps(
            {"question": question, "intent": intent.kind, "user_data": context_text,
             "conversation": history_text or None},
            ensure_ascii=False,
        )),
    ]
    from app.llm.interactive_deadline import complete_with_deadline

    calls = 0
    text = ""
    resp = None
    for max_tokens in PERSONAL_MAX_TOKENS:
        request = LLMRequest(messages=messages, task="chat", temperature=0.2, max_tokens=max_tokens)
        try:
            calls += 1
            guarded = await complete_with_deadline(provider, request, source="chat_personal", english="strict")
            resp = guarded.response
            try:
                cost = budget.estimate_cost_eur(getattr(resp, "model", None) or "unknown",
                                                resp.usage.input_tokens, resp.usage.output_tokens)
                budget.record(db, getattr(resp, "model", None) or "unknown", "chat_personal", cost,
                              resp.usage.total_tokens)
            except Exception:  # noqa: BLE001 - registrar coste nunca rompe la respuesta
                db.rollback()
            text = (resp.text or "").strip()
        except Exception as exc:  # noqa: BLE001 - proveedor caído o guard agotado
            return _response(fallback, ctx, intent, model="deterministic",
                             trace={**base_trace, "fallback": True, "fallback_reason": "provider_or_guard_failure",
                                    "error": type(exc).__name__, "provider_calls": calls}, confidence=0.8)
        if getattr(resp, "finish_reason", None) != "length":
            break
    else:
        # Cortada también con el presupuesto ampliado: nunca se muestra media frase como respuesta.
        return _response(fallback, ctx, intent, model="deterministic",
                         trace={**base_trace, "fallback": True, "fallback_reason": "truncated",
                                "provider_calls": calls}, confidence=0.8)
    bad_numbers = ungrounded_numbers(text, context_text)
    bad_tickers = ungrounded_tickers(text, context_text)
    if not text or bad_numbers or bad_tickers:
        return _response(fallback, ctx, intent, model="deterministic",
                         trace={**base_trace, "fallback": True,
                                "fallback_reason": "ungrounded" if text else "empty",
                                "ungrounded_numbers": bad_numbers[:5], "ungrounded_tickers": bad_tickers[:5],
                                "provider_calls": calls}, confidence=0.8)
    try:
        mismatched = unit_mismatched_numbers(text, context_text)
        if mismatched:
            # Medicion para decidir el endurecimiento: grep «cifra_unidad_no_anclada».
            logger.warning("cerebro personal: cifra_unidad_no_anclada n=%s modelo=%s",
                           len(mismatched), getattr(resp, "model", None) or "llm")
    except Exception:  # noqa: BLE001 - medir nunca rompe una respuesta aceptada
        logger.error("cerebro personal: medicion_unidades_fallo")
    try:
        loose_months = unanchored_months(text, context_text)
        if loose_months:
            # Cota superior (falsos positivos acotados): grep «mes_no_anclado».
            logger.warning("cerebro personal: mes_no_anclado n=%s modelo=%s",
                           len(loose_months), getattr(resp, "model", None) or "llm")
    except Exception:  # noqa: BLE001 - medir nunca rompe una respuesta aceptada
        logger.error("cerebro personal: medicion_meses_fallo")
    try:
        loose_day_months = unanchored_day_months(text, context_text)
        if loose_day_months:
            # Cota superior (par ausente del pack; forma inglesa fuera):
            # grep «dia_mes_no_anclado».
            logger.warning("cerebro personal: dia_mes_no_anclado n=%s modelo=%s",
                           len(loose_day_months), getattr(resp, "model", None) or "llm")
    except Exception:  # noqa: BLE001 - medir nunca rompe una respuesta aceptada
        logger.error("cerebro personal: medicion_dias_fallo")
    try:
        flipped = sign_mismatched_numbers(text, context_text)
        if flipped:
            # Cota superior (costes/pesos con signo legitimo): grep «signo_no_anclado».
            logger.warning("cerebro personal: signo_no_anclado n=%s modelo=%s",
                           len(flipped), getattr(resp, "model", None) or "llm")
    except Exception:  # noqa: BLE001 - medir nunca rompe una respuesta aceptada
        logger.error("cerebro personal: medicion_signos_fallo")
    try:
        wrong_top = superlative_weight_mismatch(text, context_text)
        if wrong_top:
            # Cota superior (patron estrecho, pack sin posiciones no ancla):
            # grep «superlativo_no_anclado».
            logger.warning("cerebro personal: superlativo_no_anclado n=%s modelo=%s",
                           len(wrong_top), getattr(resp, "model", None) or "llm")
    except Exception:  # noqa: BLE001 - medir nunca rompe una respuesta aceptada
        logger.error("cerebro personal: medicion_superlativos_fallo")
    try:
        wrong_extreme = extreme_pnl_mismatch(text, context_text)
        if wrong_extreme:
            # Cota superior (patron estrecho, pack sin P&L no ancla):
            # grep «extremo_pnl_no_anclado».
            logger.warning("cerebro personal: extremo_pnl_no_anclado n=%s modelo=%s",
                           len(wrong_extreme), getattr(resp, "model", None) or "llm")
    except Exception:  # noqa: BLE001 - medir nunca rompe una respuesta aceptada
        logger.error("cerebro personal: medicion_extremos_fallo")
    try:
        wrong_sector = sector_claim_mismatch(text, context_text)
        if wrong_sector:
            # Cota superior (patron estrecho, pack sin sectores no ancla):
            # grep «sector_no_anclado».
            logger.warning("cerebro personal: sector_no_anclado n=%s modelo=%s",
                           len(wrong_sector), getattr(resp, "model", None) or "llm")
    except Exception:  # noqa: BLE001 - medir nunca rompe una respuesta aceptada
        logger.error("cerebro personal: medicion_sectores_fallo")
    try:
        wrong_cheap = watchlist_cheapest_mismatch(text, context_text)
        if wrong_cheap:
            # Cota superior (patron estrecho, pack sin margenes no ancla):
            # grep «barato_no_anclado».
            logger.warning("cerebro personal: barato_no_anclado n=%s modelo=%s",
                           len(wrong_cheap), getattr(resp, "model", None) or "llm")
    except Exception:  # noqa: BLE001 - medir nunca rompe una respuesta aceptada
        logger.error("cerebro personal: medicion_barato_fallo")
    try:
        wrong_dca = dca_level_mismatch(text, context_text)
        if wrong_dca:
            # Cota superior (patron estrecho, pack sin niveles no ancla):
            # grep «nivel_dca_no_anclado».
            logger.warning("cerebro personal: nivel_dca_no_anclado n=%s modelo=%s",
                           len(wrong_dca), getattr(resp, "model", None) or "llm")
    except Exception:  # noqa: BLE001 - medir nunca rompe una respuesta aceptada
        logger.error("cerebro personal: medicion_niveles_dca_fallo")
    try:
        wrong_rating = thesis_rating_mismatch(text, context_text)
        if wrong_rating:
            # Cota superior (patron estrecho, pack sin tesis no ancla):
            # grep «rating_no_anclado».
            logger.warning("cerebro personal: rating_no_anclado n=%s modelo=%s",
                           len(wrong_rating), getattr(resp, "model", None) or "llm")
    except Exception:  # noqa: BLE001 - medir nunca rompe una respuesta aceptada
        logger.error("cerebro personal: medicion_ratings_fallo")
    try:
        wrong_status = thesis_status_mismatch(text, context_text)
        if wrong_status:
            # Cota superior (patron estrecho, pack sin tesis no ancla):
            # grep «estado_tesis_no_anclado».
            logger.warning("cerebro personal: estado_tesis_no_anclado n=%s modelo=%s",
                           len(wrong_status), getattr(resp, "model", None) or "llm")
    except Exception:  # noqa: BLE001 - medir nunca rompe una respuesta aceptada
        logger.error("cerebro personal: medicion_estados_fallo")
    try:
        wrong_expected = expected_value_mismatch(text, context_text)
        if wrong_expected:
            # Cota superior (patron estrecho, pack sin valor no ancla):
            # grep «valor_esperado_no_anclado».
            logger.warning("cerebro personal: valor_esperado_no_anclado n=%s modelo=%s",
                           len(wrong_expected), getattr(resp, "model", None) or "llm")
    except Exception:  # noqa: BLE001 - medir nunca rompe una respuesta aceptada
        logger.error("cerebro personal: medicion_valores_esperados_fallo")
    try:
        wrong_weight = weight_claim_mismatch(text, context_text)
        if wrong_weight:
            # Cota superior (patron estrecho, pack sin posiciones no ancla):
            # grep «peso_no_anclado».
            logger.warning("cerebro personal: peso_no_anclado n=%s modelo=%s",
                           len(wrong_weight), getattr(resp, "model", None) or "llm")
    except Exception:  # noqa: BLE001 - medir nunca rompe una respuesta aceptada
        logger.error("cerebro personal: medicion_pesos_fallo")
    try:
        wrong_criteria = criteria_mismatch(text, context_text)
        if wrong_criteria:
            # Cota superior (patron estrecho, tesis sin cifras no ancla):
            # grep «criterio_no_anclado».
            logger.warning("cerebro personal: criterio_no_anclado n=%s modelo=%s",
                           len(wrong_criteria), getattr(resp, "model", None) or "llm")
    except Exception:  # noqa: BLE001 - medir nunca rompe una respuesta aceptada
        logger.error("cerebro personal: medicion_criterios_fallo")
    try:
        loose_years = unanchored_years(text, context_text)
        if loose_years:
            # Cota superior (la cabecera del pack trae el ano en curso):
            # grep «anyo_no_anclado».
            logger.warning("cerebro personal: anyo_no_anclado n=%s modelo=%s",
                           len(loose_years), getattr(resp, "model", None) or "llm")
    except Exception:  # noqa: BLE001 - medir nunca rompe una respuesta aceptada
        logger.error("cerebro personal: medicion_anyos_fallo")
    try:
        wrong_currency = currency_mismatched_numbers(text, context_text)
        if wrong_currency:
            # Cota superior ($/dolar leido como USD, valor repetido sin divisa):
            # grep «divisa_no_anclada».
            logger.warning("cerebro personal: divisa_no_anclada n=%s modelo=%s",
                           len(wrong_currency), getattr(resp, "model", None) or "llm")
    except Exception:  # noqa: BLE001 - medir nunca rompe una respuesta aceptada
        logger.error("cerebro personal: medicion_divisas_fallo")
    return _response(text, ctx, intent, model=getattr(resp, "model", None) or "llm",
                     trace={**base_trace, "generated": True, "provider_calls": calls, "grounding": "ok"},
                     confidence=0.75)
