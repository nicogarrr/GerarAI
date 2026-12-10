"""Relevancia de una noticia para una empresa: criterio medible.

La empresa debe aparecer en el titular, o mencionarse al menos `MIN_BODY_MENTIONS`
veces en el texto. Una noticia que solo la nombra de pasada (p. ej. un articulo sobre
Tieto que cita a Microsoft una vez) no abre revision de tesis ni alerta "material".
"""

from __future__ import annotations

import re

_NAME_NOISE = {"inc", "corp", "corporation", "company", "co", "holdings", "holding", "group",
               "limited", "ltd", "plc", "the", "sa", "ag", "nv", "class", "common", "stock"}
MIN_BODY_MENTIONS = 3
PROMOTIONAL_NOISE_MAX_MATERIALITY = 2

_PROMOTIONAL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "listicle_stocks_to_buy",
        re.compile(
            r"\b(?:top|best|\d{1,2})\s+(?:\w+\s+){0,2}(?:stocks|shares|etfs?|picks)\s+to\s+"
            r"(?:buy|own|watch|hold|sell|avoid)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "better_buy_clickbait",
        re.compile(r"\bbetter\s+buy\b|\bwhich\s+is\s+(?:the\s+)?better\s+stock\b", re.IGNORECASE),
    ),
    (
        "forget_ticker_clickbait",
        re.compile(r"\bforget\s+[A-Z]{1,5}\b|\bbuy\s+this\s+(?:stock\s+)?instead\b", re.IGNORECASE),
    ),
    (
        "is_stock_a_buy_now",
        re.compile(
            r"\bis\s+.{1,40}\s+(?:stock\s+)?a\s+buy(?:\s+(?:right\s+now|now|today|in\s+20\d{2}))?\??",
            re.IGNORECASE,
        ),
    ),
    (
        "backtest_clickbait",
        re.compile(r"\bif\s+you(?:'d|\s+had)?\s+invested\s+[\$€£]?\d", re.IGNORECASE),
    ),
    (
        "millionaire_hype",
        re.compile(r"\bmillionaire[- ]maker\b|\bretire\s+a\s+millionaire\b", re.IGNORECASE),
    ),
    (
        "advertorial_or_sponsored",
        re.compile(
            r"\b(?:sponsored\s+content|paid\s+advertisement|advertorial|contenido\s+patrocinado|"
            r"publicidad\s+pagada|mejores\s+acciones\s+para\s+comprar|motley\s+fool\s+stock\s+advisor|"
            r"zacks\s+rank\s*#)\b",
            re.IGNORECASE,
        ),
    ),
    # Mismo criterio en castellano: el feed ingiere fuentes en ambos idiomas y
    # el clickbait en espanol no puede colarse con materialidad alta.
    (
        "listicle_acciones_es",
        re.compile(
            r"\b(?:las|los)\s+\d{1,2}\s+(?:mejores|peores)\s+(?:acciones|valores|etfs?)\b"
            r"|\b(?:las|los)\s+(?:\d{1,2}\s+)?(?:mejores|peores)\s+(?:acciones|valores|etfs?)\s+(?:para|de)\s+\w+",
            re.IGNORECASE,
        ),
    ),
    (
        "es_momento_de_comprar",
        re.compile(
            r"\b(?:es|sigue\s+siendo|ser[aá]|ser[ií]a)\s+(?:un\s+)?(?:buen\s+)?momento\s+(?:de|para)\s+(?:comprar|vender)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "si_hubieras_invertido",
        re.compile(r"\bsi\s+(?:hubieras|hubieses)\s+invertido\b", re.IGNORECASE),
    ),
    # Imperativo ANCLADO al inicio del titular: «BlackRock compra estas acciones
    # del Ibex» (tercera persona, noticia) no se marca.
    (
        "compra_estas_acciones_es",
        re.compile(r"^\s*[¡¿]?\s*(?:compra|comprar)\s+(?:estas|estos)\s+(?:\d{1,2}\s+)?(?:acciones|valores|etfs?)\b", re.IGNORECASE),
    ),
    (
        "por_que_deberias_es",
        re.compile(r"\bpor\s+qu[eé]\s+deber[ií]as\s+(?:comprar|vender)\b|\b¿?deber[ií]a\s+comprar\s+acciones\b", re.IGNORECASE),
    ),
    (
        "multiplicar_dinero_es",
        # «tu» opcional: «Multiplica por 10 tu inversión» y «multiplicará la
        # inversión». Conjugaciones con tilde incluidas.
        re.compile(r"\bmultiplic(?:a|an|ar|aste|ara|ará|aron)\s+(?:por\s+\d+\s+)?(?:tu|mi)\s+(?:dinero|inversi[oó]n)\b|\brenta\s+de\s+por\s+vida\b|\bsecreto\s+de\s+los\s+millonarios\b", re.IGNORECASE),
    ),
    (
        "acciones_baratas_oferta_es",
        # «5 acciones baratas para comprar ya», «las acciones que están de
        # oferta»: lenguaje de promoción, no análisis (el precio objetivo o el
        # PER se discuten con cifras, no con «baratas»/«oferta»).
        re.compile(
            r"\b(?:las|los)\s+(?:\d{1,2}\s+)?(?:acciones|valores)\s+(?:baratas|baratos|que\s+est[aá]n?\s+de\s+oferta|en\s+oferta)\b"
            r"|\b(?:acciones|valores)\s+(?:baratas|baratos|en\s+oferta)\s+para\s+comprar\b"
            r"|\b(?:acciones|valores)\s+(?:baratas|baratos)\s+(?:ya|ahora|hoy)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "ganar_dinero_sin_riesgo_es",
        # «Cómo ganar dinero con acciones sin riesgo»: promesa imposible.
        # Marco promocional: solo 2a persona/imperativo («gana», «cómo ganar»),
        # nunca «ganar dinero» generico: «no se puede ganar dinero sin riesgo»
        # o «ganar dinero sin riesgo es imposible» son avisos, no clickbait.
        re.compile(
            # Modal + infinitivo con lookbehind de negacion fija: «puedes
            # ganar dinero sin riesgo» marca; «no puedes…»/«nunca podrás…» no.
            r"(?<!\bno\s)(?<!\bnunca\s)\b(?:puedes|podr(?:ás|ías))\s+ganar\s+dinero[^.?!]{0,50}\bsin\s+riesgo\b"
            r"|\b(?:ganas?|gane|como\s+ganar|cómo\s+ganar)\s+dinero[^.?!]{0,50}\bsin\s+riesgo\b"
            r"|\bsin\s+riesgo[^.?!]{0,50}(?<!\bno\s)(?<!\bnunca\s)\b(?:ganas?|gane|puedes\s+ganar|podr(?:ás|ías)\s+ganar)\s+dinero\b",
            re.IGNORECASE,
        ),
    ),
    (
        "buy_stock_question_en",
        re.compile(r"\bwhy\s+you\s+should\s+(?:buy|sell)\b.{0,30}\bstock\b|\bshould\s+you\s+buy\b.{0,30}\bstock\b|\bstock\s+to\s+buy\s+and\s+hold\s+forever\b", re.IGNORECASE),
    ),
    (
        "hazte_rico_hype",
        re.compile(
            r"\bhazte\s+(?:millonario|ric[oa])\b|\bte\s+har[aá]n?\s+(?:millonario|ric[oa])\b",
            re.IGNORECASE,
        ),
    ),
)


def is_promotional_noise(
    *, headline: str | None, text: str, source: str | None = None,
) -> str | None:
    """Detecta titulares promocionales, listicles o advertorials de bajo valor fundamental."""
    lead = (headline or "").strip() or (text or "")[:300].strip()
    haystack = f"{lead}\n{(source or '').strip()}".strip()
    if not haystack:
        return None
    for reason, pattern in _PROMOTIONAL_PATTERNS:
        if pattern.search(haystack):
            return reason
    return None


def _company_terms(ticker: str | None, name: str | None) -> list[str]:
    terms = [(ticker or "").upper()]
    terms += [w for w in re.split(r"\W+", name or "") if len(w) >= 4 and w.lower() not in _NAME_NOISE]
    return [t for t in terms if t]


def _count_mentions(terms: list[str], text: str) -> int:
    return sum(len(re.findall(rf"(?<!\w){re.escape(t)}(?!\w)", text, flags=re.IGNORECASE)) for t in terms)


def company_is_central(
    ticker: str | None, name: str | None, *, headline: str | None, text: str,
    min_mentions: int = MIN_BODY_MENTIONS,
) -> bool:
    """True si la empresa esta en el titular o se menciona >= `min_mentions` veces.

    El prefijo con el ticker que anade el feed no cuenta como evidencia.
    """
    terms = _company_terms(ticker, name)
    if not terms:
        return False
    tk = re.escape((ticker or "").upper())

    def _strip(value: str) -> str:
        return re.sub(rf"^\s*\$?{tk}\b[\s:\-]*", "", value or "", flags=re.IGNORECASE) if tk else (value or "")

    head = _strip(headline or "")
    if head and _count_mentions(terms, head) > 0:
        return True
    return _count_mentions(terms, _strip(text)) >= min_mentions
