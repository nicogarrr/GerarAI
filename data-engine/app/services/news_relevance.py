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
        "sensationalist_clickbait",
        re.compile(
            r"\byou won'?t believe\b|\bshocking\b.{0,40}\b(?:stock|shares|investors?)\b"
            r"|\bthis (?:one )?stock could (?:soar|skyrocket|explode|double|triple)\b"
            r"|\b(?:soar|skyrocket|explode) (?:to|by) \d{2,3}\s?%\b"
            r"|\bno vas a creer\b|\bincre[ií]ble\b.{0,40}\b(?:acci[oó]n|acciones|bolsa)\b"
            r"|\besta acci[oó]n (?:podr[ií]a|va a) (?:dispararse|explotar|multiplicarse)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "buy_sell_hold_clickbait",
        re.compile(
            r"\bbuy,?\s*sell\s+or\s+hold\b|\bcomprar,?\s*vender\s+o\s+mantener\b"
            r"|\b\d{1,2}\s+(?:reasons?|razones)\s+(?:to|para)\s+(?:buy|sell|comprar|vender)\b"
            r"|\bshould\s+you\s+buy\b[^.?!]{0,60}\bbefore\b",
            re.IGNORECASE,
        ),
    ),
    # Formas habituales que escapaban con materialidad alta (auditoría
    # 2026-12-15, a05b9d3f): lista de analistas, «next Nvidia», predicción
    # de precio y pregunta de compra a inversores.
    (
        "analysts_love_listicle",
        re.compile(
            r"\b\d{1,2}\s+(?:\w+\s+){0,2}(?:stocks|shares)\s+(?:analysts?|wall street)\s+"
            r"(?:love|like|favor|are buying)\b"
            r"|\bstocks?\s+analysts?\s+(?:love|are buying)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "next_big_thing_clickbait",
        re.compile(
            r"\bnext\s+(?:nvidia|apple|tesla|amazon|microsoft|meta|alphabet|google)\b"
            r"|\b(?:la|el)\s+pr[oó]xim[oa]\s+(?:nvidia|apple|tesla|amazon|microsoft|meta)\b"
            r"|\bunder[- ]the[- ]radar\s+stock\b",
            re.IGNORECASE,
        ),
    ),
    (
        "screaming_buy_clickbait",
        re.compile(
            r"\bscreaming\s+buy\b|\bno[- ]brainer\s+(?:buy|stock)\b"
            r"|\bmust[- ]buy\s+stock\b|\bbuy\s+hand\s+over\s+fist\b",
            re.IGNORECASE,
        ),
    ),
    (
        "price_prediction_clickbait",
        re.compile(
            r"\bstock\s+price\s+prediction\b"
            r"|\bprice\s+prediction\s+for\b[^.?!]{0,40}\b20\d{2}\b"
            r"|\bpredicci[oó]n\s+del\s+precio\b[^.?!]{0,40}\b20\d{2}\b",
            re.IGNORECASE,
        ),
    ),
    (
        "should_investors_buy",
        re.compile(r"\bshould\s+(?:investors|you)\s+(?:buy|sell)\b", re.IGNORECASE),
    ),
    (
        "hazte_rico_hype",
        re.compile(
            r"\bhazte\s+(?:millonario|ric[oa])\b|\bte\s+har[aá]n?\s+(?:millonario|ric[oa])\b",
            re.IGNORECASE,
        ),
    ),
    # Géneros que escapaban (ronda 2026-12-15b): renta pasiva, enriquecerse
    # rápido, lista sin cuantificador («Stocks to watch: ...» no lleva
    # top/best/dígito), predicción de precio en pregunta y «top picks».
    (
        "passive_income_hype",
        re.compile(
            r"\bpassive\s+income\b|\bingresos\s+pasivos\b"
            r"|\bget\s+rich\s+quick\b|\bmake\s+money\s+fast\b"
            r"|\bhacerse\s+ric[oa]\s+r[aá]pido\b|\bganar\s+dinero\s+r[aá]pido\b",
            re.IGNORECASE,
        ),
    ),
    (
        "stocks_to_buy_watch_listicle",
        re.compile(
            r"^\s*(?:dividend\s+|growth\s+|value\s+|ai\s+)?stocks\s+to\s+(?:buy|watch|own)\b"
            r"|\b(?:dividend|growth|value)\s+stocks\s+to\s+(?:buy|watch|own)\b"
            r"|\btop\s+(?:analyst\s+)?picks\b|\banalysts?'\s+top\s+picks\b",
            re.IGNORECASE,
        ),
    ),
    # Brecha de curiosidad (auditoría 2026-12-15): promete el desenlace sin
    # decir el hecho; no es crónica aunque cite a la empresa.
    (
        "curiosity_gap_clickbait",
        re.compile(
            r"\besto es lo que (?:pasar[aá]|ocurrir[aá]|suceder[aá])\b"
            r"|\bnadie (?:se lo )?esperaba\b|\blo que nadie te cuenta\b"
            r"|\bno te lo vas a creer\b|\bte sorprender[aá]\b"
            r"|\bwhat happens next will\b|\bthis is what will happen to\b[^.?!]{0,40}\bstock\b",
            re.IGNORECASE,
        ),
    ),
    (
        "price_reach_prediction",
        re.compile(
            r"\bwill\b[^.?!]{0,40}\bstock\b[^.?!]{0,30}\b(?:reach|hit|be\s+worth)\b"
            r"|\bprediction\b[^.?!]{0,40}\bworth\s+[\$€£]",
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


# Género editorial sin hecho primario: opinión, lista o rumor. Auditoría
# 2026-12-16 (nota alertas 4,5/10): artículos de opinión/listas salían
# «críticos» porque la materialidad suma familias de keywords del texto
# (earnings+dividend+contract = 9) y un término negativo («overvalued»)
# convertía ese 9 en crítica, sin que hubiera filing, guidance ni evento
# corporativo que revisar hoy. El género manda sobre las keywords:
# opinión/lista => materialidad máxima 2 y sin revisión de tesis (como el
# ruido promocional); rumor => máximo 6, por debajo del umbral de
# revisión (7), hasta que una fuente primaria lo confirme. Las fuentes
# primarias (SEC/IR/CNMV) quedan exentas en el llamador: un 8-K no es
# opinión aunque su titular contenga «reportedly» en una cita.
RUMOR_MAX_MATERIALITY = 6
# Nota de analista (precio objetivo/rating): información real, pero no un
# hecho de la empresa. Sin techo, el vocabulario del resumen
# (earnings+revenue+contract+dividend+SEC) la ponía en 9/10, por encima
# de un recorte de guidance (8/10): la jerarquía salía invertida
# (auditoría 2026-12-18, NVDA/Iberdrola). Techo como el rumor: por
# debajo del umbral de revisión, sin borrarla ni ocultarla.
ANALYST_MAX_MATERIALITY = 6

_ANALYST_ACTION = re.compile(
    r"\b(?:price target|precio objetivo|target price)\b"
    r"|\b(?:upgrades?|downgrades?|initiates?|reiterates?|maintains?)\b[^.?!]{0,60}"
    r"\b(?:rating|coverage|overweight|underweight|outperform|underperform|"
    r"neutral|buy|sell|hold)\b"
    r"|\b(?:rating|coverage)\s+(?:upgrade|downgrade|initiated|reiterated)\b"
    r"|\bPT\s+(?:raised|lowered|cut|hiked|trimmed)\b"
    r"|\b(?:eleva|recorta|sube|baja|mantiene|reitera)\b[^.?!]{0,40}"
    r"\b(?:precio objetivo|recomendaci[oó]n)\b"
    # «Analysts see 40% upside»: veredicto profesional sin hecho de la
    # empresa; mismo techo que precio objetivo/rating, no materialidad
    # de hecho duro ni severidad crítica en la bandeja.
    r"|\banalysts?\s+(?:see|sees|expect|expects|forecast)\b[^.?!]{0,40}"
    r"\b(?:upside|downside)\b"
    r"|\blos analistas\s+(?:ven|esperan|prev[eé]n)\b[^.?!]{0,40}"
    r"\b(?:potencial|recorrido)\b",
    re.IGNORECASE,
)
# Rescate: la nota trae el hecho duro con su verbo (presenta resultados,
# recorta guidance, anuncia adquisición/dividendo...), no solo menciona
# el vocabulario. Antes «ahead of earnings» o citar «revenue» rescataba
# la nota de analista del agrupado y del techo: mencionar resultados
# futuros no es el hecho.
_ANALYST_ACTION_RESCUE = re.compile(
    r"\b(?:reports?|reported|beats?|miss(?:es|ed)?|tops?)\b[^.?!]{0,40}"
    r"\b(?:earnings|revenue|estimates|expectations|results|resultados|ingresos)\b"
    r"|\b(?:cuts?|raises?|lowers?|withdraws?|recorta|eleva|rebaja)\b[^.?!]{0,30}"
    r"\b(?:guidance|outlook|forecast|previsiones)\b"
    r"|\b(?:announces?|agrees?|completes?|anuncia|acuerda|cierra)\b[^.?!]{0,40}"
    r"\b(?:acquisition|merger|buyback|dividend|adquisici[oó]n|fusi[oó]n|recompra|dividendo)\b"
    r"|\b(?:lawsuit|antitrust|demanda|despidos|layoffs?)\b",
    re.IGNORECASE,
)


def is_analyst_action_headline(title: str | None) -> bool:
    """Nota de analista (precio objetivo/rating) sin hecho material propio."""
    text = (title or "").strip()
    return bool(text and _ANALYST_ACTION.search(text)
                and not _ANALYST_ACTION_RESCUE.search(text))

_GENRE_PATTERNS: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("opinion", "opinion_section", re.compile(
        r"^\s*(?:opinion|commentary|opini[oó]n|comentario)\s*[:|\u2013-]",
        re.IGNORECASE)),
    ("opinion", "first_person_verdict", re.compile(
        r"\b(?:i|we)\s+(?:think|believe|expect|would\s+(?:buy|sell|avoid|own))\b"
        r"|\bwhy\s+(?:i|we)\s+(?:am\s+|are\s+)?(?:buying|selling|avoiding|bullish|bearish)\b"
        r"|\bwhy\s+i\s+(?:sold|bought)\b|\bmy\s+take\b"
        r"|\bin\s+my\s+(?:view|opinion)\b|\bcreo\s+que\b"
        r"|\bpor\s+qu[eé]\s+(?:vender[ií]a|comprar[ií]a|evitar[ií]a)\b"
        r"|\ben\s+mi\s+opini[oó]n\b",
        re.IGNORECASE)),
    ("opinion", "valuation_verdict", re.compile(
        r"\b(?:is|looks|seems|remains)\s+(?:still\s+)?(?:overvalued|undervalued)\b"
        r"|\b(?:overvalued|undervalued)\s+stock\b"
        r"|\b(?:est[aá]|sigue)\s+(?:sobrevalorad[oa]|infravalorad[oa])\b"
        # Veredictos de valoración que escapaban (re-test 2026-12-19:
        # opinión RKLB «crítica» por encima del cierre de adquisición
        # «alta»): «priced for perfection», valoración estirada o
        # acciones caras/baratas son juicio editorial, no hecho. El
        # productor ya los marcaba dirección negativa sin género, y
        # esa combinación (materialidad alta + negativo) es justo la
        # que fabrica una crítica sin evento confirmado.
        r"|\bpriced\s+for\s+perfection\b"
        r"|\b(?:stretched|rich|full|demanding)\s+valuation\b"
        r"|\bvaluation\s+(?:concern|risk|is\s+(?:stretched|rich|full))\b"
        r"|\b(?:shares?|stock)\s+(?:is|are|looks?|seems?)\s+(?:still\s+)?"
        r"(?:overpriced|underpriced|fully\s+valued|too\s+expensive|"
        r"too\s+cheap|not\s+worth)\b"
        r"|\bcase\s+(?:against|for)\s+(?:owning|buying|selling)\b"
        r"|\bupside\s+(?:is\s+)?(?:limited|capped)\b"
        r"|\brisk[/ ]reward\s+(?:is\s+)?(?:unattractive|poor|unfavorable|"
        r"unfavourable)\b"
        r"|\bprecio\s+(?:exigente|descontado)\b"
        r"|\bvaloraci[oó]n\s+(?:exigente|estirada|ajustada)\b",
        re.IGNORECASE)),
    ("opinion", "buy_sell_verdict", re.compile(
        r"\btime\s+to\s+(?:sell|buy|trim|exit)\b"
        r"|\b(?:is|remains)\s+a\s+(?:sell|buy|hold)\b"
        r"|\bes\s+momento\s+de\s+vender\b"
        r"|\bwhat\s+investors\s+(?:should|need\s+to)\s+(?:know|do)\b"
        r"|\bqu[eé]\s+deben\s+saber\s+los\s+inversores\b"
        r"|\bhere'?s\s+why\b[^.?!]{0,60}\b(?:could|might|may|should)\b",
        re.IGNORECASE)),
    ("opinion", "buy_question_verdict", re.compile(
    # Formas editoriales habituales que escapaban (auditoría 2026-12-16
    # 12:08, opinión/lista crítica/alta en RKLB/ASTS/LYFT/MITK/DOX/HIMS/
    # BAC/MSTR/NVO): pregunta de compra, comparativa, predicción, lista
    # de razones y explicador de movimiento sin hecho nuevo.
        r"\b(?:is|are)\s+[^.?!]{0,60}\b(?:a\s+)?(?:buy|sell|hold)\b[^.?!]{0,30}\?"
        r"|\bshould\s+(?:you|investors)\s+(?:buy|sell|own|avoid)\b"
        r"|\bbuy,?\s*sell,?\s*or\s+hold\b|\bbetter\s+buy\b"
        r"|\bwhich\s+(?:stock\s+)?is\s+(?:the\s+)?(?:better|best)\b"
        r"|\bprediction\s*[:\-]|\bpredicci[oó]n\s*[:\-]"
        r"|\b\d{1,2}\s+reasons?\s+to\s+(?:buy|sell|own|avoid)\b"
        r"|\breasons?\s+to\s+(?:buy|sell)\b[^.?!]{0,40}\bstock\b"
        r"|\bforget\s+[^.?!]{0,40},\s*buy\b"
        r"|\bif\s+you(?:'d| had)\s+invested\b"
        r"|\b(?:smartest|best|top)\b[^.?!]{0,50}\bstocks?\s+to\s+buy\b"
        r"|\bstocks?\s+to\s+buy\s+(?:right\s+now|now|today|this\s+(?:month|week|year))\b"
        r"|\btoo\s+late\s+to\s+buy\b|\bworth\s+buying\b"
        r"|\bwhy\s+[^.?!]{0,60}\bstock\s+is\s+(?:plunging|soaring|surging|sinking|jumping|tumbling)\b"
        r"|\b(?:top|best)\s+\d{1,2}\s+(?:\w+\s+){0,2}?(?:stocks|shares)\b"
        r"|\bmejor\s+compra\b|\brazones\s+para\s+(?:comprar|vender)\b"
        r"|\bqu[eé]\s+acciones\s+comprar\b|\bes\s+momento\s+de\s+comprar\b"
        r"|\b(?:bull|bear)\s+case\b|\bcaso\s+(?:alcista|bajista)\b|\b(?:screaming|no[-\s]?brainer|still)\s+(?:a\s+)?(?:buy|sell)\b|\b(?:is|remains|looks)\s+(?:still\s+)?(?:a\s+)?(?:screaming\s+|no[-\s]?brainer\s+)?(?:buy|sell|bargain)\b|\b(?:don'?t|do\s+not|never)\s+buy\b|\bavoid\b[^.?!]{0,40}\b(?:stock|shares)\b|\b(?:looks|seems|is)\s+(?:still\s+)?(?:expensive|cheap)\b|\bmore\s+room\s+to\s+run\b|\bwhy\b[^.?!]{0,60}\b(?:stock|shares)\b[^.?!]{0,40}\bcould\b|\boportunidad\s+de\s+compra\b|\bno\s+comprar\b"
        # Veredictos sin hecho que escapaban en Noticias y bandeja:
        # «must-own», «case for owning», buen momento para entrar y
        # predicción de precio a años vista son opinión, no evento.
        r"|\bmust[- ](?:own|buy|have)\b[^.?!]{0,30}\bstock\b"
        r"|\bcase\s+for\s+(?:owning|buying|selling|avoiding)\b"
        r"|\b(?:buen\s+)?momento\s+para\s+(?:entrar|comprar|vender)\b"
        r"|\bwhere\s+will\b[^.?!]{0,50}\bstock\s+be\s+in\b"
        r"|\bqu[eé]\s+precio\s+tendr[aá]\b[^.?!]{0,40}\ben\s+\d+\s+a[ñn]os\b",
        re.IGNORECASE)),
    ("list", "numbered_stock_list", re.compile(
        r"^\s*(?:these\s+)?\d{1,2}\s+(?:\w+\s+){0,3}?(?:stocks|shares|etfs?)\b"
        r"|\b\d{1,2}\s+(?:stocks|shares)\s+(?:that|with|paying|for)\b"
        r"|\band\s+\d{1,2}\s+other\s+(?:stocks|shares)\b",
        re.IGNORECASE)),
    ("list", "lista_acciones", re.compile(
        r"^\s*(?:estas\s+|los\s+|las\s+)?\d{1,2}\s+(?:\w+\s+){0,2}?(?:acciones|valores|etfs?)\b"
        r"|\b\d{1,2}\s+(?:acciones|valores)\s+(?:que|con|para|de)\b",
        re.IGNORECASE)),
    ("rumor", "reportedly_rumor", re.compile(
        r"\breportedly\b|\brumou?red\b|\brumou?rs?\b"
        r"|\bspeculat(?:ion|ive)\b|\bse\s+rumorea\b|\brumores\s+de\b"
        r"|\bespeculaci[oó]n\b",
        re.IGNORECASE)),
    ("rumor", "unnamed_sources", re.compile(
        r"\baccording\s+to\s+(?:sources|people\s+familiar)\b"
        r"|\bsources\s+(?:say|said|tell)\b|\bpeople\s+familiar\s+with\b"
        r"|\bseg[uú]n\s+fuentes\b|\bis\s+said\s+to\s+be\b",
        re.IGNORECASE)),
    ("rumor", "may_consider", re.compile(
        r"\b(?:may|might|could)\s+(?:be\s+)?(?:considering|explore|weigh)\b"
        r"|\bpodr[ií]a\s+estar\s+considerando\b",
        re.IGNORECASE)),
)


# Plataformas cuyo contenido por defecto es opinión de contribuyentes
# o análisis editorial, no crónica: la misma pieza que en Reuters sería
# noticia, ahí es un veredicto sin hecho nuevo salvo que el titular
# declare el hecho duro con su verbo. Son tier_5 (proveedor de datos),
# así que el techo por calidad de fuente no las capa y una opinión con
# vocabulario material salía crítica (re-test 2026-12-19, RKLB).
_OPINION_PLATFORM_SOURCE = re.compile(
    r"\b(?:seeking\s*alpha|motley\s*fool|fool\.com|simply\s*wall\s*st|"
    r"gurufocus|zacks|24/7\s*wall\s*st|investorplace|barchart)\b",
    re.IGNORECASE,
)
# Hecho duro declarado en el titular: rescata la pieza de una plataforma
# de opinión (y solo eso; mencionar «earnings» de pasada no rescata).
_HARD_FACT_HEADLINE = re.compile(
    r"\b(?:reports?|reported|beats?|miss(?:es|ed)?|tops?|presenta|"
    r"publica)\b[^.?!]{0,40}\b(?:earnings|revenue|estimates|results|"
    r"resultados|ingresos|beneficio)\b"
    r"|\b(?:cuts?|raises?|lowers?|withdraws?|recorta|eleva|rebaja)\b"
    r"[^.?!]{0,30}\b(?:guidance|outlook|forecast|previsiones|dividend|"
    r"dividendo)\b"
    r"|\b(?:announces?|agrees?|completes?|closes?|anuncia|acuerda|"
    r"cierra|completa)\b[^.?!]{0,50}\b(?:acquisition|merger|buyback|"
    r"dividend|contract|adquisici[oó]n|fusi[oó]n|recompra|dividendo|"
    r"contrato)\b"
    r"|\b(?:files?|filed|presents?)\b[^.?!]{0,30}\b(?:8-k|10-q|10-k|"
    r"20-f|6-k)\b"
    r"|\b(?:bankruptcy|quiebra|fraud\s+charges?|lawsuit|demanda|"
    r"layoffs?|despidos|recall|resign\w*|dimite|dimisi[oó]n|"
    r"fda\s+(?:approv\w+|reject\w+)|aprobaci[oó]n\s+de\s+la\s+fda)\b",
    re.IGNORECASE,
)


def is_opinion_platform_source(source: str | None) -> bool:
    """Fuente cuyo género por defecto es opinión/análisis editorial."""
    return bool(source and _OPINION_PLATFORM_SOURCE.search(source))


def opinion_list_rumor_reason(
    headline: str | None, source: str | None = None,
) -> tuple[str, str] | None:
    """(género, patrón) si el titular es opinión/lista/rumor, o None.

    Solo el titular: el género lo declara el titular, y buscar en el
    cuerpo marcaría crónicas que citan una opinión ajena. Un hecho duro
    («X cuts guidance», «X files 8-K») no casa ningún patrón. Con
    `source` de plataforma de opinión, el titular sin hecho duro
    declarado es opinión aunque no traiga veredicto explícito: la
    procedencia es parte del género.
    """
    text = (headline or "").strip()
    if not text:
        return None
    for genre, name, pattern in _GENRE_PATTERNS:
        if pattern.search(text):
            return genre, name
    if is_analyst_action_headline(text):
        return "analyst", "analyst_action"
    if is_opinion_platform_source(source) and not _HARD_FACT_HEADLINE.search(text):
        return "opinion", "opinion_platform_source"
    return None


def _is_primary_tier(source_tier: str | None) -> bool:
    return (source_tier or "").strip().lower().startswith(("tier_1", "tier_2", "tier_3"))


def genre_materiality_cap(
    headline: str | None, source_tier: str | None = None,
    source: str | None = None,
) -> float | None:
    """Techo de materialidad por género editorial, o None si es un hecho.

    Único criterio para ingesta y lectura: antes solo la lectura capaba
    opinión/lista/rumor, así que la fila nacía con score alto y
    requires_update y cada superficie tenía que acordarse de caparla.
    Fuentes primarias exentas: un filing no es opinión aunque cite un
    rumor."""
    if _is_primary_tier(source_tier):
        return None
    genre = opinion_list_rumor_reason(headline, source)
    if genre is None:
        return None
    if genre[0] == "rumor":
        return float(RUMOR_MAX_MATERIALITY)
    if genre[0] == "analyst":
        return float(ANALYST_MAX_MATERIALITY)
    return float(PROMOTIONAL_NOISE_MAX_MATERIALITY)


def news_genre_tier(
    headline: str | None, source_tier: str | None = None,
    source: str | None = None,
) -> int:
    """Jerarquía editorial para elegir representante de una historia:
    0 hecho material, 1 rumor/nota de analista, 2 opinión/lista.

    La misma historia sindicada llega como hecho (Reuters) y como
    opinión/lista reescrita después; el representante era la copia más
    reciente y la opinión tapaba el hecho (titular, score y revisión
    de la opinión, el hecho escondido en coverage)."""
    if _is_primary_tier(source_tier):
        return 0
    genre = opinion_list_rumor_reason(headline, source)
    if genre is None:
        return 0
    return 1 if genre[0] in ("rumor", "analyst") else 2


def effective_requires_update(
    requires_update: bool | None, effective_score: float | None, *,
    headline: str | None, source_tier: str | None = None,
    portfolio_weight: float | None = None, source: str | None = None,
) -> bool:
    """requires_update servido, coherente con la materialidad servida.

    Solo degrada, nunca promueve: la política de antigüedad ya se
    aplicó en ingesta y un hecho viejo no reabre revisión en lectura.
    Pero una fila heredada opinión/lista/analista con score capado en
    lectura (2 o 6) seguía sirviendo requires_update=True y abría
    revisión de tesis sin hecho. Opinión/lista/analista nunca abren;
    el resto exige el mismo umbral de ingesta sobre el score efectivo
    (>=7, o >=6 con peso en cartera >=10 %)."""
    if not requires_update:
        return False
    if news_genre_tier(headline, source_tier, source) == 2:
        return False
    genre = None if _is_primary_tier(source_tier) else opinion_list_rumor_reason(headline, source)
    if genre is not None and genre[0] == "analyst":
        return False
    if effective_score is None:
        return True
    if effective_score >= 7:
        return True
    return bool(
        portfolio_weight is not None
        and portfolio_weight >= 0.10
        and effective_score >= 6
    )


def _company_terms(ticker: str | None, name: str | None) -> list[str]:
    terms = [(ticker or "").upper()]
    terms += [w for w in re.split(r"\W+", name or "") if len(w) >= 4 and w.lower() not in _NAME_NOISE]
    return [t for t in terms if t]


def _count_mentions(terms: list[str], text: str) -> int:
    """Menciones sin doble conteo: «Banco Santander» no son dos citas
    (frase + «Santander») de la misma aparición. Sin esto, dos apariciones
    de la frase sumaban 4 y una noticia ajena que nombraba dos veces a la
    empresa pasaba como protagonista (auditoría 2026-12-14). Se cuentan
    primero los términos largos y se borra lo casado antes de seguir."""
    remaining = text or ""
    total = 0
    for term in sorted({t for t in terms if t}, key=len, reverse=True):
        pattern = re.compile(rf"(?<!\w){re.escape(term)}(?!\w)", flags=re.IGNORECASE)
        total += len(pattern.findall(remaining))
        remaining = pattern.sub(" ", remaining)
    return total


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
    # Noticia de la clase hermana (BRK.A en la ficha de BRK.B, GOOG en la
    # de GOOGL): cita al emisor, pero no a ESTA cotización; no es central
    # para ella aunque nombre al emisor muchas veces.
    if headline_sibling_class_only(ticker, name, headline):
        return False
    # Otra cotización/valor del grupo (filial cotizada, preferentes de
    # la filial) sin mención de matriz: no abre revisión de ESTA ficha
    # aunque el hecho sea material para ese otro valor.
    if headline_other_listed_entity_only(ticker, name, headline):
        return False
    tk = re.escape((ticker or "").upper())

    def _strip(value: str) -> str:
        return re.sub(rf"^\s*\$?{tk}\b[\s:\-]*", "", value or "", flags=re.IGNORECASE) if tk else (value or "")

    head = _strip_place_mentions(_strip(headline or ""), terms)
    if head and _count_mentions(terms, head) > 0:
        return True
    # Titular-topónimo: que el cuerpo repita el nombre desnudo de la
    # ciudad («Brookfield officials… Brookfield crews…») no convierte
    # la noticia local en central para la cotizada; solo rescata una
    # mención corporativa inequívoca en el cuerpo.
    if headline_place_only(ticker, name, headline) and not _has_corporate_mention(
        ticker, distinctive_terms(ticker, name), text,
    ):
        return False
    if _count_mentions(terms, _strip_place_mentions(_strip(text), terms)) < min_mentions:
        return False
    return not headline_sibling_class_only(ticker, name, text)


# Palabras del nombre que NO citan a la empresa sueltas: «Banco de España»
# no es Banco Santander, «Grupo México» no es Grupo Bimbo (medido
# 2026-12-07). La cita válida es el token distintivo (Santander, Bimbo),
# el nombre completo, un alias verificado o el ticker con contexto.
_GENERIC_NAME_WORDS = {
    "banco", "banca", "banque", "grupo", "groupe", "gruppo", "gruppe",
    "sociedad", "sociedade", "societe", "compania", "compañia", "empresa",
    "caixa", "cajas", "bank", "bancorp", "financial", "finance", "capital",
    "energy", "energia", "power", "global", "international", "industries",
    "technologies", "technology", "systems", "solutions", "services",
    "health", "pharma", "motors", "airlines", "properties", "realty",
    "inmobiliaria", "fidelity", "paramount", "patterson", "mueller",
    "lineage", "american", "general", "united", "national", "first",
    "new", "royal", "standard", "premier", "summit", "pinnacle",
    # Sector/forma societaria que sola cita a cualquiera: «Whole Foods»
    # no es Ebro Foods, «property prices» no es Camden Property Trust,
    # «trust in banks» no cita a ningún trust. La frase completa
    # («Ebro Foods») y el token distintivo («Ebro», «Camden») siguen
    # citando; lo genérico suelto, no.
    "foods", "food", "beverages", "beverage", "brands", "brand",
    "products", "product", "stores", "retail", "property", "estate",
    "trust", "mortgage", "clase", "serie", "series", "common",
    "preferred", "ordinary", "units", "unit",
}
_FINANCE_CONTEXT = re.compile(
    r"\b(?:shares?|stock|acciones|bolsa|earnings|resultados|beneficio|"
    r"dividendo|dividend|revenue|ingresos|guidance|analyst|analistas|"
    r"price target|precio objetivo|NYSE|NASDAQ|BME|IBEX)\b",
    re.IGNORECASE,
)


def distinctive_terms(
    ticker: str | None, name: str | None, aliases: tuple[str, ...] = (),
) -> list[str]:
    """Términos que sí citan a la empresa en un titular."""
    terms: list[str] = []
    words = [w for w in re.split(r"\W+", name or "") if w]
    distinctive = [
        w for w in words
        if len(w) >= 4 and w.lower() not in _NAME_NOISE
        and w.lower() not in _GENERIC_NAME_WORDS
    ]
    terms.extend(distinctive)
    if len(words) >= 2:
        phrase = " ".join(
            w for w in words if w.lower().strip(".") not in _NAME_NOISE
        )
        if phrase and phrase.lower() not in {t.lower() for t in terms}:
            terms.append(phrase)
    terms.extend(a for a in aliases if a)
    return terms


# --- Topónimo homónimo de la empresa (auditoría 2026-12-15: BN) ---
# «Brookfield, Wisconsin» es una ciudad, no Brookfield Corporation (BN):
# el token distintivo casaba y la noticia local salía etiquetada BN en
# Noticias/«Para ti». Una mención con forma de lugar (ciudad de X,
# X, <estado>, X <estado>, ayuntamiento/policía de X) no cita a la
# empresa; se retira antes de contar y solo cuenta otra mención real
# («Brookfield Corporation anuncia…», «Brookfield Asset Management…»).
_US_STATES = (
    "Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|"
    "Florida|Georgia|Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|"
    "Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|Mississippi|"
    "Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|"
    "New York|North Carolina|North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|"
    "Rhode Island|South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont|"
    "Virginia|Washington|West Virginia|Wisconsin|Wyoming|District of Columbia|"
    # Provincias canadienses: «Brookfield, Nova Scotia» también es lugar.
    "Ontario|Quebec|Québec|British Columbia|Alberta|Manitoba|Saskatchewan|"
    "Nova Scotia|New Brunswick|Newfoundland and Labrador|Prince Edward Island|"
    "Yukon|Northwest Territories|Nunavut"
)
# Abreviaturas AP de estado tras coma: «Brookfield, Conn.», «…, Mass.».
_AP_STATE_ABBR = (
    "Ala|Ariz|Ark|Calif|Colo|Conn|Del|Fla|Ga|Ill|Ind|Kan|Ky|La|Mass|Md|"
    "Mich|Minn|Miss|Mo|Mont|Neb|Nev|N\\.H|N\\.J|N\\.M|N\\.Y|N\\.C|N\\.D|"
    "Okla|Ore|Pa|R\\.I|S\\.C|S\\.D|Tenn|Tex|Vt|Va|Wash|W\\.Va|Wis|Wisc|Wyo"
)
_US_STATE_ABBR = (
    "AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|"
    "MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|"
    "VT|VA|WA|WV|WI|WY|DC"
)
# «Santander, Cantabria», «Ebro, Zaragoza»: la región tras coma marca
# lugar, como el estado tras coma en EE. UU.
_ES_PLACES = (
    "España|Cantabria|Asturias|Galicia|Andalucía|Cataluña|Catalunya|"
    "Valencia|Aragón|Navarra|La Rioja|País Vasco|Castilla y León|"
    "Castilla-La Mancha|Extremadura|Murcia|Baleares|Canarias|Madrid|"
    "Zaragoza|Sevilla|Bilbao|Málaga|Alicante|Córdoba|Valladolid|Vigo|"
    "Gijón|Oviedo|Granada|Pamplona|Almería|Burgos|Salamanca|Logroño|"
    "Badajoz|Huelva|Lleida|Tarragona|León|Cádiz|Jaén|Ourense|Girona|"
    "Lugo|Cáceres|Melilla|Ceuta"
)
_PLACE_SUFFIX = (
    r"(?:city council|town council|school district|police(?: department)?|"
    r"fire department|mayor|town hall|city hall|high school|public library|"
    r"ayuntamiento|alcalde|polic[ií]a local|area|residents?|students?|voters?|"
    r"homeowners?|neighbou?rhood|community|schools?|downtown|"
    # Lugar/institución local y persona local: «Brookfield Zoo»,
    # «Brookfield man charged…», «Brookfield woman wins…» no citan a BN.
    r"zoo|aquarium|museum|mall|man|woman|men|women|teen|boy|girl|couple|"
    r"vecinos|estudiantes|barrio|comunidad|"
    # Institución/tema del lugar que escapaba (re-test 2cf76501):
    # «Brookfield Academy/Library/Public Schools/Township»,
    # «Brookfield weather/elections/property taxes/home prices» son
    # la ciudad como adjetivo, no la cotizada. El sufijo societario
    # («Corporation», «Asset Management») no está aquí y sigue citando.
    r"academy|library|libraries|public schools|school board|township|"
    r"village board|town board|suburb|weather|forecast|elections?|"
    r"mayoral|property taxes|home prices|housing market|"
    r"biblioteca|colegio|instituto|elecciones|"
    # Re-test 304d5179 (7,8): institución/tema local que aún escapaba:
    # «Brookfield Memorial Hospital», «Brookfield officials/roads/
    # traffic/crime/real estate/events», «Brookfield family/native»,
    # deporte escolar («Brookfield East football»). Ninguna es forma
    # societaria: «Brookfield Corporation/Asset Management» sigue
    # citando y un verbo de la empresa («Brookfield anuncia…») no casa.
    r"hospital|church|park|station|airport|officials|roads?|traffic|"
    r"crime|real estate|homes|apartments|restaurants|events|"
    r"family|native|football|basketball|baseball|soccer|athletics|"
    r"taxes|budget|zoning|parque|iglesia|hospital|tr[aá]fico|"
    r"delincuencia|inmobiliaria|eventos|familia|"
    # Re-test 2026-12-19: deporte escolar («Brookfield boys/girls/
    # varsity basketball»), vendedores y feria local («Brookfield
    # vendors/farmers market/craft fair») y suceso policial con el
    # lugar como adjetivo («Brookfield police chase» ya casaba por
    # police; «Brookfield robbery/arrest» no). Ninguna es forma
    # societaria ni verbo de la empresa.
    r"boys|girls|varsity|junior varsity|men'?s|women'?s|"
    r"vendors?|farmers market|craft fair|festival|parade|"
    r"robbery|burglary|arrests?|shooting|stabbing|homicide|theft|"
    r"vendedores|feria|fiestas|robo|atraco|detenidos?)"
)


def _strip_place_mentions(text: str, terms: list[str]) -> str:
    """Retira menciones-lugar de los términos distintivos (ver arriba)."""
    out = text or ""
    for term in sorted({t for t in terms if len(t) >= 4}, key=len, reverse=True):
        t = re.escape(term)
        out = re.sub(
            rf"\b(?:city|town|village|borough|municipality|county|ciudad|pueblo|"
            rf"municipio|provincia|comarca|ayuntamiento|alcalde|alcaldesa|concejo)"
            rf"\s+(?:of|de|del)\s+{t}\b",
            " ", out, flags=re.IGNORECASE)
        out = re.sub(rf"\b{t}\s*,\s*(?:{_ES_PLACES})\b", " ", out, flags=re.IGNORECASE)
        # Hidrónimo homónimo: «río Ebro», «cuenca del Ebro», «Ebro River»,
        # «crecida del Ebro», «el Ebro se desborda / a su paso por…» hablan
        # del río, no de Ebro Foods (ni «Amazon River» de Amazon). Solo se
        # retira la mención con forma geográfica; «Ebro Foods presenta
        # resultados» no casa ninguna de estas formas y sigue citando.
        out = re.sub(
            rf"\b(?:r[ií]o|river|cuenca|valle|delta|cauce|afluente|desembocadura|"
            rf"ribera|orilla|embalse|presa|canal|bah[ií]a|golfo|estrecho)"
            rf"\s+(?:de|del|of\s+the|of)?\s*{t}\b",
            " ", out, flags=re.IGNORECASE)
        out = re.sub(
            rf"\b{t}\s+(?:river|r[ií]o|delta|valley|basin)\b",
            " ", out, flags=re.IGNORECASE)
        out = re.sub(
            rf"\b(?:crecida|caudal|desbordamiento|inundaci[oó]n|inundaciones|nivel)"
            rf"\s+(?:de|del|en\s+el|en\s+la)\s+{t}\b",
            " ", out, flags=re.IGNORECASE)
        out = re.sub(
            rf"\b{t},?\s+(?:se\s+desborda|desborda|inunda|a\s+su\s+paso\s+por|"
            rf"baja\s+con\s+fuerza|crece\s+con\s+fuerza)\b",
            " ", out, flags=re.IGNORECASE)
        out = re.sub(rf"\b{t}\s*,\s*(?:{_US_STATES})\b", " ", out, flags=re.IGNORECASE)
        # Abreviatura solo en mayúsculas: «Brookfield, WI» sí; «…, in» no.
        out = re.sub(rf"\b{t}\s*,\s*(?-i:{_US_STATE_ABBR})\b", " ", out)
        out = re.sub(rf"\b{t}\s+(?:{_US_STATES})\b", " ", out, flags=re.IGNORECASE)
        # Formas locales habituales que escapaban: «Brookfield, Wis.»,
        # «Brookfield (Wisconsin)», «Brookfield, Waukesha County»,
        # «downtown Brookfield», «Brookfield residents/students/area».
        out = re.sub(rf"\b{t}\s*,\s*(?:{_AP_STATE_ABBR})\.?\b", " ", out, flags=re.IGNORECASE)
        out = re.sub(rf"\b{t}\s*\(\s*(?:{_US_STATES})\s*\)", " ", out, flags=re.IGNORECASE)
        out = re.sub(rf"\b{t}\s*,\s*[A-Z][\w'-]+(?:\s+[A-Z][\w'-]+)?\s+County\b", " ", out)
        out = re.sub(rf"\bdowntown\s+{t}\b", " ", out, flags=re.IGNORECASE)
        # Institución local con nombre intermedio en mayúscula:
        # «Brookfield Central High School», «Brookfield East students»,
        # «Brookfield Square mall». La palabra intermedia debe ser
        # nombre propio; un verbo en minúscula («Brookfield anuncia
        # una biblioteca») es cita de la empresa y no se retira.
        out = re.sub(
            rf"\b{t}\s+(?:[A-Z][\w'-]+\s+){{1,2}}(?i:{_PLACE_SUFFIX})\b", " ", out)
        # Aposición de lugar: «Brookfield, a Milwaukee suburb, …».
        out = re.sub(
            rf"\b{t}\s*,\s+(?:a|an|the)\s+(?:[\w'-]+\s+){{0,3}}"
            rf"(?:suburb|town|city|village|community)\b",
            " ", out, flags=re.IGNORECASE)
        # Persona/suceso local con preposición: «Man from Brookfield
        # charged…», «Woman killed in Brookfield crash», «Crash near
        # Brookfield injures…». Sin esta forma («Shares in Brookfield
        # rose», «executive from Brookfield resigns») no se toca.
        out = re.sub(
            rf"\b(?:man|woman|teen|boy|girl|couple|family|resident|hombre|"
            rf"mujer|vecino|vecina)\s+(?:from|de)\s+{t}\b",
            " ", out, flags=re.IGNORECASE)
        out = re.sub(
            rf"\b(?:in|near|outside|en|cerca\s+de)\s+{t}\s+"
            rf"(?:crash|fire|flood|shooting|accident|incendio|accidente|"
            rf"injures?|kills?|dies|road|traffic|robbery|burglary|"
            rf"stabbing|homicide|theft|arrests?|investigation|"
            rf"festival|fair|parade|vendors?|police|school)\b",
            " ", out, flags=re.IGNORECASE)
        # Dateline en mayúsculas y estado sin coma (re-test 304d5179):
        # «BROOKFIELD — City council approves…», «Brookfield WI
        # approves new library». La dateline exige el término en
        # mayúsculas (forma AP del lugar); el estado sin coma solo
        # abreviaturas que no son palabra inglesa («IN/OR/ME» fuera,
        # «Brookfield in talks…» no se toca) y sin continuación
        # financiera («Brookfield WI shares…» no es forma de lugar).
        out = re.sub(
            rf"^\s*{re.escape(term.upper())}\s*(?:—|–|--)\s*", " ", out)
        out = re.sub(
            rf"\b{t}\s+(?-i:WI|IL|CT|MA|VT|NH|RI|DE|MD|VA|WV|NC|SC|GA|FL|"
            rf"AL|MS|TN|KY|OH|MI|MN|IA|MO|AR|LA|TX|KS|NE|SD|ND|MT|WY|CO|"
            rf"NM|AZ|UT|NV|CA|WA|ID|AK|PA|NJ|DC)\b"
            rf"(?!\s+(?i:shares?|stock|earnings|dividend|revenue)\b)",
            " ", out)
        # Lugar con preposición y continuación temporal/local en mitad
        # de frase: «Festival in Brookfield this weekend», «Restaurant
        # opens in Brookfield on Friday», «...en Santander este sábado».
        # La continuación financiera («shares in Brookfield rose») no
        # está en la lista y sigue citando.
        out = re.sub(
            rf"\b(?:in|near|at|outside|for)\s+{t}\s+(?:on|this|next|after|"
            rf"before|during|for\s+the|draws|hosts|welcomes|celebrates|"
            rf"festival|fair|parade|event|vendors?)\b",
            " ", out, flags=re.IGNORECASE)
        out = re.sub(
            rf"\b(?:en|cerca\s+de)\s+{t}\s+(?:este|esta|el\s+pr[oó]ximo|"
            rf"la\s+pr[oó]xima|tras|durante|con\s+motivo)\b",
            " ", out, flags=re.IGNORECASE)
        # Posesivo local: «Brookfield's mayor announces road repairs».
        out = re.sub(rf"\b{t}(?:-area|(?:'s|’s)?\s+{_PLACE_SUFFIX})\b", " ", out, flags=re.IGNORECASE)
        # Lugar al cierre: «New restaurant opens in Brookfield» (con
        # continuación financiera —«shares in Brookfield rose»— no se toca).
        out = re.sub(rf"\b(?:in|near|outside)\s+{t}\s*(?=[.!?]|$)", " ", out, flags=re.IGNORECASE)
        # Equivalente en español: «abre un restaurante en Santander».
        out = re.sub(
            rf"\b(?:en|cerca\s+de|a\s+las\s+afueras\s+de)\s+{t}\s*(?=[.!?]|$)",
            " ", out, flags=re.IGNORECASE)
    return out


def headline_place_only(
    ticker: str | None, name: str | None, headline: str | None,
    aliases: tuple[str, ...] = (),
) -> bool:
    """El titular solo nombra a la empresa como topónimo (BN/Brookfield).

    Para cerrar el bypass del vínculo «sobre» en lectura: un alias de
    ingesta no convierte la noticia local en noticia de la empresa si la
    única mención distintiva del titular es la forma de lugar.
    """
    terms = distinctive_terms(ticker, name, aliases)
    text = headline or ""
    if not terms or _count_mentions(terms, text) == 0:
        return False
    return _count_mentions(terms, _strip_place_mentions(text, terms)) == 0


# Rescate corporativo de un titular-topónimo: la frase completa
# («Brookfield Corporation», «Banco Santander»), el token con forma
# societaria («Brookfield Asset Management») o el token en una frase
# con contexto de mercado estrecho («Brookfield shares rose…»).
# «Revenue»/«resultados» no rescatan: el presupuesto local también
# habla de ingresos («Brookfield officials said revenue from property
# taxes rose»).
_CORPORATE_SUFFIX = (
    r"(?:corporation|corp|inc|company|asset management|wealth management|"
    r"renewables?|infrastructure|properties|partners|capital|energy|"
    r"financial|consumer finance|bank|banco)"
)
_MARKET_SENTENCE = re.compile(
    r"\b(?:shares?|stock|dividend|earnings|guidance|analysts?|price target|"
    r"buyback|NYSE|NASDAQ|acciones|bolsa|dividendo|precio objetivo|"
    r"recompra|acquisition|merger|takeover|adquisici[oó]n|fusi[oó]n|"
    r"deliveries|production|backlog|entregas|producci[oó]n)\b",
    re.IGNORECASE,
)


def _has_corporate_mention(
    ticker: str | None, terms: list[str], text: str | None,
) -> bool:
    """Mención inequívoca de la empresa (no del topónimo) en `text`."""
    body = _strip_place_mentions(text or "", terms)
    if not body.strip():
        return False
    tk = (ticker or "").strip().upper()
    if tk and re.search(
        rf"(?:\$|\b(?:NYSE|NASDAQ|AMEX|BME|LSE|EPA|ETR|MCE)\s*:\s*)"
        rf"{re.escape(tk)}\b",
        body, flags=re.IGNORECASE,
    ):
        return True
    for term in terms:
        if " " in term and _count_mentions([term], body) > 0:
            return True
        if re.search(
            rf"(?<!\w){re.escape(term)}\s+{_CORPORATE_SUFFIX}\b",
            body, flags=re.IGNORECASE,
        ):
            return True
    for sentence in re.split(r"(?<=[.!?])\s+", body):
        if _count_mentions(terms, sentence) > 0 and _MARKET_SENTENCE.search(sentence):
            return True
    return False


# --- Clase de acción hermana: otra cotización del mismo emisor ---
# «BRK.A shares top $700,000» salía en la ficha de BRK.B y «Alphabet
# Class C (GOOG)…» en la de GOOGL: el token del emisor (Berkshire,
# Alphabet) citaba igual para todas sus clases, aunque el titular
# especificara otra cotización con otro precio y otro voto. Regla
# general, sin mapa por ticker: si el texto especifica una clase o un
# ticker hermano (misma raíz con otro sufijo de clase, o raíz que difiere
# en la letra de clase) y nunca especifica ESTA clase ni ESTE ticker, no
# es noticia de esta cotización. Si nombra ambas clases, o al emisor sin
# especificar clase («Berkshire Hathaway earnings beat»), sigue valiendo
# para todas: el hecho es del emisor.
_CLASS_WORD = r"(?:[Cc]lass|[Cc]lase|[Ss]erie|[Ss]eries)"


def _own_share_class(ticker: str | None, name: str | None) -> str | None:
    """Clase propia según el nombre («Alphabet Inc. Class A») o el sufijo
    del ticker («BRK.B», «BF/A»); None si ninguna fuente la declara."""
    match = re.search(rf"\b{_CLASS_WORD}\s+(?-i:([A-Z]))\b", name or "")
    if match:
        return match.group(1)
    match = re.match(r"^[A-Z]{1,6}[.\-/]([A-Z])$", (ticker or "").strip().upper())
    return match.group(1) if match else None


def _cited_share_classes(text: str) -> set[str]:
    """Clases especificadas en el texto: «Class A», «clase C»,
    «Class A and B shares» (ambas). La letra debe ir en mayúscula:
    «class a citizen» no especifica ninguna cotización."""
    classes: set[str] = set()
    for match in re.finditer(
        rf"\b{_CLASS_WORD}\s+(?-i:([A-Z]))(?:\s+(?:and|y|&)\s+(?-i:([A-Z])))?\b",
        text or "",
    ):
        classes.add(match.group(1))
        if match.group(2):
            classes.add(match.group(2))
    return classes


def _ticker_context_tokens(text: str) -> tuple[set[str], set[str]]:
    """Tokens en contexto de ticker: (fuertes, débiles).

    Fuertes: cashtag, «NASDAQ: GOOG» o «(GOOG)» — citan una cotización
    concreta. Débiles: «GOOG shares» o el token que abre el titular.
    Solo cuentan tokens en mayúsculas: «Alphabet shares» es el nombre,
    no un ticker.
    """
    token = r"([A-Z]{1,6}(?:[.\-/][A-Z])?)"
    strong: set[str] = set()
    for pattern in (
        rf"\${token}\b",
        rf"\b(?:NYSE|NASDAQ|AMEX|BME|LSE|EPA|ETR|MCE)\s*:\s*{token}\b",
        rf"\({token}\)",
    ):
        strong.update(m.group(1) for m in re.finditer(pattern, text or ""))
    weak: set[str] = set()
    for match in re.finditer(
        rf"\b{token}\s+(?:shares?|stock|acciones)\b", text or "", flags=re.IGNORECASE,
    ):
        if match.group(1) == match.group(1).upper():
            weak.add(match.group(1))
    leading = re.match(rf"^\s*\$?{token}\b", text or "")
    if leading and leading.group(1) == leading.group(1).upper():
        weak.add(leading.group(1))
    return strong, weak


def _sibling_ticker_relation(own: str, token: str) -> str | None:
    """Cómo se relaciona `token` con el ticker propio si parece otra
    clase del mismo emisor: «suffix» (BRK.A/BRK.B, HEI/HEI.A), «prefix»
    (GOOG/GOOGL, FOX/FOXA, UA/UAA) o «last» (LBRDA/LBRDK, DISCA/DISCK:
    misma raíz, difiere la letra de clase). La raíz desnuda de un ticker
    con sufijo («BRK» a secas) es ambigua entre clases y no excluye."""
    own = own.replace("-", ".").replace("/", ".")
    token = token.replace("-", ".").replace("/", ".")
    if not own or token == own:
        return None
    own_base, _, own_suffix = own.partition(".")
    token_base, _, token_suffix = token.partition(".")
    if own_suffix and token_suffix and own_base == token_base:
        return "suffix"
    if token_suffix and not own_suffix and token_base == own:
        return "suffix"
    if "." in own or "." in token:
        return None
    if token == own[:-1] or own == token[:-1]:
        return "prefix"
    if len(own) == len(token) >= 4 and own[:-1] == token[:-1]:
        return "last"
    return None


def headline_sibling_class_only(
    ticker: str | None, name: str | None, headline: str | None,
) -> bool:
    """El texto especifica solo la clase hermana, nunca esta cotización.

    Para cerrar el bypass del vínculo «sobre» en lectura, como
    `headline_place_only`: que la ingesta vinculara la fila a BRK.B por
    el alias «Berkshire» no convierte la noticia de BRK.A en noticia de
    BRK.B. Sin clase propia conocida, una forma débil («GOOG shares»)
    no basta para excluir —podría ser otro emisor—; hace falta la cita
    fuerte de la cotización («NASDAQ: GOOG», «$GOOG», «(GOOG)») o la
    clase declarada en el nombre propio.
    """
    text = (headline or "").strip()
    own = (ticker or "").strip().upper()
    if not text or not own:
        return False
    # La etiqueta de feed («BRK.B: …», «BRK.B BRK.A …») no es cita propia:
    # se retira antes de buscar el ticker propio en el resto del texto.
    body = re.sub(rf"^\s*\$?{re.escape(own)}\s*[:\-–]\s*", "", text, flags=re.IGNORECASE)
    body = re.sub(
        rf"^\s*{re.escape(own)}\s+(?=[A-Z]{{2,6}}(?:[.\-/][A-Z])?\b)", "", body,
    )
    # La raíz propia dentro del ticker hermano («HEI» en «HEI.A») no es
    # cita propia: el sufijo de clase que sigue la convierte en la otra
    # cotización.
    if re.search(
        rf"(?<![\w$]){re.escape(own)}(?![\w]|[.\-/][A-Z]\b)",
        body, flags=re.IGNORECASE,
    ):
        return False
    own_class = _own_share_class(ticker, name)
    cited = _cited_share_classes(text)
    if own_class and own_class in cited:
        return False
    if own_class and cited - {own_class}:
        return True
    strong, weak = _ticker_context_tokens(text)
    for token in strong | weak:
        relation = _sibling_ticker_relation(own, token)
        if relation == "suffix":
            return True
        if relation in ("prefix", "last") and (own_class or token in strong):
            return True
    return False


# --- Titular genérico de mercado: contexto, no hecho material ---
# «Stock market today», «stocks to watch», cierre de índices… con
# materialidad heredada >=7 salían como «crítica» de una empresa
# (auditoría 2026-12-15). Sin señal de hecho material de la empresa
# (resultados, guidance, fusión, demanda, dividendo…) se capa por
# debajo de crítico; sigue visible como contexto de mercado.
_GENERIC_MARKET = re.compile(
    r"\b(?:stock market|wall street|market)\s+(?:today|wrap|recap|update|live)\b"
    r"|\bstocks?\s+(?:to watch|making the biggest moves|in focus)\b"
    r"|\bwhat to know\b[^.]{0,60}\b(?:market|stocks?|wall street)\b"
    r"|\b(?:dow|s&p(?:\s?500)?|nasdaq|ibex(?:\s?35)?|stocks?|shares?)\s+"
    r"(?:rises?|rose|falls?|fell|closes?|closed|opens?|opened|edges?|slips?|"
    r"gains?|drops?|dropped|climbs?|sinks?|sube|baja|cae|cierra|abre)\b"
    # Formas que escapaban (a05b9d3f): futuros, apertura europea y
    # «Ibex 35 abre…» / «la bolsa española cierra…» con el 35 en medio.
    r"|\b(?:dow|s&p(?:\s?500)?|nasdaq|stock|index)\s+futures\s+"
    r"(?:rise|rose|fall|fell|edge|edges|slip|slips|gain|gains|drop|drops|"
    r"climb|climbs|mixed|flat|higher|lower)\b"
    r"|\b(?:european|asian|global)\s+stocks?\s+"
    r"(?:open|opens|opened|close|closes|closed|rise|rose|fall|fell|edge|"
    r"edges|higher|lower|mixed)\b"
    r"|\bibex\s?35\s+(?:abre|abren|cierra|cierran|sube|suben|baja|bajan|cae|caen)\b"
    r"|\b(?:la\s+)?bolsa(?:\s+espa[ñn]ola)?\s+"
    r"(?:abre|abren|cierra|cierran|sube|suben|baja|bajan|cae|caen)\b"
    r"|\b(?:premarket|after[- ]hours|midday|morning)\s+(?:movers|wrap|recap)\b"
    r"|\bmarket\s+(?:movers|snapshot|summary)\b",
    re.IGNORECASE,
)
_MATERIAL_EVENT = re.compile(
    r"\b(?:earnings|revenue|guidance|merger|acquisition|takeover|bankruptcy|"
    r"lawsuit|antitrust|fda|approval|dividend|buyback|layoffs?|recall|"
    r"investigat\w*|resign\w*|appoint\w*|contract|resultados|ingresos|"
    r"beneficio|fusi[oó]n|adquisici[oó]n|quiebra|demanda|dividendo|despidos|"
    r"dimite|dimisi[oó]n|nombramiento|contrato|multa|investigaci[oó]n|"
    r"fed|federal reserve|central bank|rate (?:cut|hike)|interest rates?|"
    r"inflation|cpi|payrolls|gdp|tariffs?|recession|bce|tipos de inter[eé]s|"
    r"inflaci[oó]n|aranceles|recesi[oó]n)\b",
    re.IGNORECASE,
)
GENERIC_MARKET_MAX_MATERIALITY = 4.0


def is_generic_market_headline(headline: str | None) -> bool:
    text = (headline or "").strip()
    # «Earnings season» es calendario, no hecho material de una empresa:
    # no rescata el titular genérico de apertura/cierre.
    material_text = re.sub(r"\bearnings\s+season\b", " ", text, flags=re.IGNORECASE)
    return bool(text and _GENERIC_MARKET.search(text) and not _MATERIAL_EVENT.search(material_text))


def headline_cites_company(
    ticker: str | None, name: str | None, headline: str | None,
    aliases: tuple[str, ...] = (),
) -> bool:
    """El titular trata de ESTA empresa (no la menciona de pasada).

    Vale el token distintivo del nombre («Santander gana…»), el nombre
    completo, un alias verificado, el cashtag/bolsa:ticker, o el ticker
    suelto solo si es largo y no es palabra corriente o trae contexto
    financiero. El prefijo «NVDA » que pega el feed no cuenta: tras
    quitarlo debe quedar cita real en el resto del titular.
    """
    text = (headline or "").strip()
    if not text:
        return False
    # Especifica solo la clase hermana (BRK.A para BRK.B, GOOG/Class C
    # para GOOGL): el token del emisor no la convierte en cita de esta
    # cotización.
    if headline_sibling_class_only(ticker, name, text):
        return False
    # Filial cotizada / preferentes de la filial sin mención de matriz
    # ni de este ticker: cita a otro valor del grupo, no a esta ficha.
    if headline_other_listed_entity_only(ticker, name, text, aliases):
        return False
    tk = (ticker or "").upper()
    if tk:
        if re.search(rf"\${re.escape(tk)}\b", text, flags=re.IGNORECASE):
            return True
        if re.search(
            rf"\b(?:NYSE|NASDAQ|AMEX|BME|LSE|EPA|ETR|MCE)\s*:\s*{re.escape(tk)}\b",
            text, flags=re.IGNORECASE,
        ):
            return True
        # Prefijo de feed: ticker en MAYÚSCULAS («NVDA Fastenal…») o con
        # separador («NVDA: …»). «Meta presenta…» es cita del nombre, no
        # etiqueta: no se quita.
        text = re.sub(rf"^\s*\$?{re.escape(tk)}\s*[:\-–]\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(rf"^\s*{re.escape(tk)}\s+", "", text)
    terms = distinctive_terms(ticker, name, aliases)
    if terms and _count_mentions(terms, _strip_place_mentions(text, terms)) > 0:
        return True
    # Ticker suelto solo en mayúsculas: si el ticker es también una
    # palabra homónima (EBRO/el río Ebro, AENA), su forma natural en el
    # titular es el nombre o el topónimo, no la cotización; la cita por
    # nombre ya pasó por el filtro de topónimos de arriba.
    if tk and re.search(rf"(?<![\w$]){re.escape(tk)}(?![\w])", text):
        # Ticker corto o palabra corriente: solo con contexto financiero.
        # Ticker largo distintivo (NVDA, ASTS) cita por sí solo.
        if len(tk) >= 4 and tk.lower() not in _GENERIC_NAME_WORDS:
            return True
        return bool(_FINANCE_CONTEXT.search(text))
    return False


# --- Marca filial/franquicia tangencial (auditoría 2026-12-17: BRK.B) ---
# «Berkshire Hathaway HomeServices …» cita el nombre de la matriz solo como
# prefijo de una marca filial/franquicia distinta (oficina local, agente,
# anuncio inmobiliario): pasaba company_is_relevant por la frase completa y
# llenaba la ficha de BRK.B de ruido local. Lo mismo con «Santander Consumer
# Finance», «Brookfield Asset Management» o «Tesla Energy» en su versión
# local/comercial. Regla general, sin lista por ticker: si TODA cita de la
# empresa en el titular es el nombre (o su token distintivo) seguido de una
# forma societaria/sectorial que forma otra entidad («HomeServices»,
# «Energy», «Asset Management», «Consumer Finance»…) y no hay señal
# material/financiera en el titular ni en el lead del resumen, es noticia de
# la filial, no de la cotizada. Un hecho material de la filial sí entra
# («Berkshire Hathaway Energy to acquire…», «…Asset Management closes $5B
# fund»): lo rescata la señal, no el nombre.
_ENTITY_SUFFIX_WORDS = {
    "homeservices", "energy", "automotive", "insurance", "realty",
    "properties", "mortgage", "securities", "wealth", "banking", "bank",
    "airlines", "airways", "renewable", "renewables", "infrastructure",
    "healthcare", "pharmaceuticals", "pharma", "financial", "finance",
    "capital", "ventures", "partners", "management", "services",
    "solutions", "technologies", "systems", "networks", "media",
    "entertainment", "foods", "beverages", "retail", "stores",
    "partnership", "preferred", "units",
}
_ENTITY_SUFFIX_PHRASES = (
    "asset management", "wealth management", "consumer finance",
    "real estate", "home services", "capital markets",
    "investment management", "private equity", "credit card",
    "life insurance", "health insurance",
)
# Señal que rescata a la filial: hecho material o contexto de mercado en el
# titular. «fund/investment/stake» entran porque cerrar un fondo o tomar una
# participación es el hecho material típico de una gestora filial y no casa
# _MATERIAL_EVENT; un anuncio local no los trae.
_SUBSIDIARY_RESCUE = re.compile(
    r"\b(?:fund|fondo|investment|inversi[oó]n|stake|participaci[oó]n|"
    r"portfolio|cartera de inversi[oó]n|ipo|salida a bolsa|acquir\w*|"
    r"profit|profits|sales|net income|quarterly results|beneficio neto|"
    r"ventas netas)\b",
    re.IGNORECASE,
)
# En el resumen solo rescata el lead con hecho duro: la coletilla del
# agregador («shares», «analyst») no convierte el anuncio local en material.
_SUBSIDIARY_SUMMARY_RESCUE = re.compile(
    r"\b(?:earnings|revenue|profit|guidance|dividend|buyback|acquisition|"
    r"merger|takeover|bankruptcy|layoffs?|lawsuit|antitrust|regulat\w*|"
    r"investigat\w*|recall|shutdown|outage|breach|resultados|ingresos|"
    r"beneficio|dividendo|adquisici[oó]n|fusi[oó]n|despidos|demanda|"
    r"multa|investigaci[oó]n)\b",
    re.IGNORECASE,
)


def _entity_suffix_follows(rest: str) -> bool:
    """True si tras la cita viene una forma de entidad filial.

    Acepta la forma directa («… Hathaway HomeServices»), la frase de dos
    palabras («… Asset Management») y una palabra de marca intermedia en
    mayúscula antes de la forma («… Hathaway GUARD Insurance»). El posesivo
    de la matriz («Berkshire Hathaway's HomeServices unit») también es
    marca filial; el de un hecho («…'s earnings») no, porque «earnings»
    no es forma de entidad.
    """
    tail = rest.lstrip()
    if tail.startswith(("'s ", "’s ")):
        tail = tail[3:].lstrip()
    words = re.findall(r"[A-Za-zÀ-ÿ][\wÀ-ÿ]*", tail)
    if not words:
        return False
    lowered = [w.lower() for w in words]
    if " ".join(lowered[:2]) in _ENTITY_SUFFIX_PHRASES:
        return True
    if lowered[0] in _ENTITY_SUFFIX_WORDS:
        return True
    # Marca intermedia: una sola palabra con mayúscula inicial (o sigla)
    # seguida de la forma. Un verbo en minúscula («… Hathaway anuncia su
    # filial de energía») es cita de la matriz, no de la marca.
    return (
        len(words) >= 2
        and (words[0][:1].isupper() or words[0].isupper())
        and (
            lowered[1] in _ENTITY_SUFFIX_WORDS
            or " ".join(lowered[1:3]) in _ENTITY_SUFFIX_PHRASES
        )
    )


def headline_subsidiary_brand_only(
    ticker: str | None, name: str | None, headline: str | None,
    summary: str | None = None, aliases: tuple[str, ...] = (),
) -> bool:
    """El titular solo cita a la empresa como prefijo de una marca filial.

    Sin cita en el titular devuelve False (manda la relevancia normal por
    resumen); con una cita autónoma de la matriz («…; Berkshire Hathaway
    reports earnings») también. La señal material del titular o del lead
    del resumen rescata la noticia de la filial.
    """
    text = (headline or "").strip()
    if not text:
        return False
    if (
        _MATERIAL_EVENT.search(text)
        or _FINANCE_CONTEXT.search(text)
        or _SUBSIDIARY_RESCUE.search(text)
    ):
        return False
    if summary and _SUBSIDIARY_SUMMARY_RESCUE.search(summary[:240]):
        return False
    # Cashtag o bolsa:ticker citan la cotización, no la marca local.
    tk = (ticker or "").strip().upper()
    if tk and re.search(
        rf"(?:\$|\b(?:NYSE|NASDAQ|AMEX|BME|LSE|EPA|ETR|MCE)\s*:\s*){re.escape(tk)}\b",
        text, flags=re.IGNORECASE,
    ):
        return False
    bases = sorted(
        {t for t in distinctive_terms(ticker, name, aliases) if t},
        key=len, reverse=True,
    )
    if not bases:
        return False
    # Ocurrencias con la base más larga primero y sin doble conteo: la
    # frase completa («Berkshire Hathaway») consume su aparición antes de
    # que el token suelto («Berkshire») la reclasifique.
    occupied: list[tuple[int, int]] = []
    subsidiary = 0
    standalone = 0
    for base in bases:
        for match in re.finditer(
            rf"(?<!\w){re.escape(base)}(?!\w)", text, flags=re.IGNORECASE,
        ):
            span = (match.start(), match.end())
            if any(span[0] < end and start < span[1] for start, end in occupied):
                continue
            occupied.append(span)
            if _entity_suffix_follows(text[match.end():]):
                subsidiary += 1
            else:
                standalone += 1
    return subsidiary > 0 and standalone == 0


# --- Filial cotizada / otro valor del grupo (re-test 2026-12-19: BN) ---
# «Brookfield Renewable Partners (NYSE: BEP) declares distribution» y
# las preferentes de la filial salían como noticia MATERIAL de BN: la
# señal material (dividendo/distribución) rescataba la marca filial y
# el token compartido citaba a la matriz. Regla general, sin mapa de
# filiales: si el titular especifica OTRA cotización (cashtag, bolsa:
# ticker o ticker entre paréntesis distinto del propio) o la forma de
# valor de la filial (preferentes, units, distribución de la
# partnership) y nunca nombra a la matriz (nombre completo, forma
# societaria propia o ticker propio), es noticia de ese otro valor,
# no de esta ficha. Si nombra a la matriz («Brookfield Corporation
# anuncia que su filial…», «BN shares…») entra como antes; y un hecho
# material de filial sin forma de valor ni otra cotización («…Asset
# Management closes $5B fund») conserva el rescate anterior.
_LISTED_SECURITY_FORM = re.compile(
    r"\bpreferred\s+(?:shares?|stock|units?|securities)\b"
    r"|\b(?:declares?|announces?|pays?)\b[^.?!]{0,40}\bdistribution\b"
    r"|\bdistribution\s+(?:declared|announced|of\s+\$)\b"
    r"|\bpartners?\s+l\.?\s?p\.?\b|\bpartnership\s+units?\b"
    r"|\bacciones\s+preferentes\b|\bparticipaciones\s+preferentes\b",
    re.IGNORECASE,
)
_PARENT_CORPORATE_FORM = (
    r"(?:corporation|corp|inc|company|plc|holdings|group|sa|ag|nv|se)"
)


def _has_parent_mention(
    ticker: str | None, name: str | None, text: str | None,
    aliases: tuple[str, ...] = (),
) -> bool:
    """Mención de la matriz como tal: ticker propio en contexto, nombre
    completo o token distintivo con su forma societaria («Brookfield
    Corporation», «Banco Santander»). El token desnudo no basta: es el
    que comparte con la filial y con el topónimo."""
    body = text or ""
    if not body.strip():
        return False
    own = (ticker or "").strip().upper()
    if own:
        strong, weak = _ticker_context_tokens(body)
        if own in strong or own in weak:
            return True
    words = [w for w in re.split(r"\W+", name or "") if w]
    phrase = " ".join(
        w for w in words if w.lower().strip(".") not in _NAME_NOISE
    )
    if len(phrase.split()) >= 2 and _count_mentions([phrase], body) > 0:
        return True
    for term in distinctive_terms(ticker, name, aliases):
        if " " in term:
            continue
        if re.search(
            rf"(?<!\w){re.escape(term)}\s+{_PARENT_CORPORATE_FORM}\b",
            body, flags=re.IGNORECASE,
        ):
            return True
    return False


def headline_other_listed_entity_only(
    ticker: str | None, name: str | None, headline: str | None,
    aliases: tuple[str, ...] = (),
) -> bool:
    """El titular es de otra cotización/valor del grupo, no de esta.

    Como `headline_sibling_class_only` pero entre entidades distintas
    que comparten el token de marca: especifica otro ticker o la forma
    de valor de la filial y nunca nombra a la matriz ni a este ticker.
    """
    text = (headline or "").strip()
    own = (ticker or "").strip().upper()
    if not text or not own:
        return False
    # La etiqueta de feed con el ticker propio no es mención de matriz.
    body = re.sub(
        rf"^\s*\$?{re.escape(own)}\s*[:\-–]\s*", "", text, flags=re.IGNORECASE,
    )
    if _has_parent_mention(ticker, name, body, aliases):
        return False
    bases = sorted(
        {t for t in distinctive_terms(ticker, name, aliases) if t},
        key=len, reverse=True,
    )
    if not bases:
        return False
    occupied: list[tuple[int, int]] = []
    subsidiary = 0
    standalone = 0
    for base in bases:
        for match in re.finditer(
            rf"(?<!\w){re.escape(base)}(?!\w)", body, flags=re.IGNORECASE,
        ):
            span = (match.start(), match.end())
            if any(span[0] < end and start < span[1] for start, end in occupied):
                continue
            occupied.append(span)
            if _entity_suffix_follows(body[match.end():]):
                subsidiary += 1
            else:
                standalone += 1
    if subsidiary == 0 or standalone > 0:
        return False
    strong, _weak = _ticker_context_tokens(body)
    if {token for token in strong if token != own}:
        return True
    return bool(_LISTED_SECURITY_FORM.search(body))


def company_is_relevant(
    ticker: str | None, name: str | None, *, headline: str | None,
    summary: str | None, aliases: tuple[str, ...] = (),
) -> bool:
    """Relevancia para la ficha/feed de la empresa.

    Titular que la cita, o resumen donde es protagonista (>=3 menciones
    distintivas). Una mención de pasada en un artículo de otra empresa
    (SAN recibía noticias ajenas; NVDA, titulares de Fastenal/Novo) no
    entra. Sin nombre ni alias conocidos no se puede afirmar relevancia
    por texto: solo el ticker con contexto (headline_cites_company).
    """
    # Filial cotizada / otro valor del grupo: solo entra si el resumen
    # nombra a la matriz como tal (nombre completo o ticker propio);
    # repetir la marca de la filial no la convierte en noticia suya.
    # Y si el resumen sí nombra a la matriz como actor, eso basta: el
    # titular ya es un hecho de un valor del grupo, así que no se le
    # exige además el mínimo de menciones de protagonista (la matriz
    # puede salir dos veces —«X Corporation said… X Corporation shares
    # rose»— y seguir siendo noticia suya).
    if headline_other_listed_entity_only(ticker, name, headline, aliases):
        return _has_parent_mention(ticker, name, summary, aliases)
    # Marca filial tangencial: la cita es solo el prefijo de otra entidad
    # («Berkshire Hathaway HomeServices…») sin señal material; ni el
    # titular ni un resumen que repite la marca la hacen noticia suya.
    # Un resumen que nombra a la matriz como tal sí la rescata (es el
    # mismo rescate que el de la filial cotizada de arriba).
    if headline_subsidiary_brand_only(
        ticker, name, headline, summary, aliases,
    ) and not _has_parent_mention(ticker, name, summary, aliases):
        return False
    if headline_cites_company(ticker, name, headline, aliases):
        return True
    terms = distinctive_terms(ticker, name, aliases)
    if not terms:
        return False
    # Titular-topónimo (re-test 304d5179): el resumen de la noticia
    # local repite el nombre desnudo de la ciudad y pasaba como
    # protagonista (>=3 menciones con lead), aunque el titular solo
    # nombraba el lugar. Sin mención corporativa inequívoca en el
    # resumen no es noticia de la empresa, la llame el llamante que
    # la llame (ficha, novedades o narrativa de tesis).
    if headline_place_only(
        ticker, name, headline, aliases,
    ) and not _has_corporate_mention(ticker, terms, summary):
        return False
    tk = re.escape((ticker or "").upper())
    body = summary or ""
    if tk:
        body = re.sub(rf"^\s*\$?{tk}\s*[:\-–]\s*", "", body, flags=re.IGNORECASE)
        body = re.sub(rf"^\s*{tk}\s+", "", body)
    body = _strip_place_mentions(body, terms)
    if _count_mentions(terms, body) < MIN_BODY_MENTIONS:
        return False
    # Protagonista, no citada al final: la primera mención distintiva debe
    # caer en el lead del resumen. Una review de Nintendo que menciona el
    # chip de Nvidia en el tercer párrafo no es noticia de Nvidia aunque
    # la nombre tres veces después (auditoría 2026-12-14: Nintendo→NVDA,
    # Danone→BN heredadas bajo el ticker equivocado).
    lead = body[:240]
    if _count_mentions(terms, lead) < 1:
        return False
    # Protagonista solo por repetición del token desnudo no basta: el
    # resumen de la noticia local (vendedores, policía, deporte) y el
    # de otra empresa (Danone/Mars citando el token de pasada) lo
    # repetían tres veces sin una sola mención corporativa. Sin cita
    # en el titular, el resumen debe traer la mención inequívoca:
    # nombre completo, forma societaria, ticker en contexto o frase
    # de mercado/operación con el token.
    if not _has_corporate_mention(ticker, terms, body):
        return False
    # Protagonista del resumen, pero especificando solo la clase hermana
    # («Alphabet Class C shares…» tres veces, nunca GOOGL/Class A): es
    # noticia de la otra cotización, no de esta ficha.
    return not headline_sibling_class_only(ticker, name, body)


# --- Ruido no financiero asociado a una empresa (auditoría 2026-12-15) ---
# Citar a la empresa no basta: una reseña de videojuego en la ficha de MSFT,
# un titular lifestyle o un suceso asociado a una empresa en cartera pasaban
# company_is_relevant y encabezaban «Para ti» por pura recencia. Estos temas
# solo entran si traen señal financiera/operativa verificable en el texto
# (cifras, mercado, regulación, producción...); sin ella no son noticia de la
# empresa para invertir, aunque el proveedor la etiquete con su ticker.
_STRONG_FINANCIAL_SIGNAL = re.compile(
    r"\b(?:earnings|revenue|sales|profit|loss|guidance|dividend|buyback|share price|shares (?:rise|rose|fall|fell|drop\w*|jump\w*|slide|gain\w*|of)|stock|"
    r"price target|analyst|forecast|quarter|fiscal|subscribers?|units sold|market share|"
    r"acquisition|merger|takeover|layoffs?|job cuts|lawsuit|antitrust|regulat\w*|investigat\w*|"
    r"fine|recall|production|plant|factory|supply|shutdown|halt\w*|outage|breach|hack\w*|"
    r"resultados|ingresos|ventas|beneficio|p[eé]rdidas|dividendo|acciones|bolsa|"
    r"precio objetivo|analistas|trimestre|suscriptores|cuota de mercado|adquisici[oó]n|"
    r"fusi[oó]n|despidos|demanda|multa|investigaci[oó]n|producci[oó]n|f[aá]brica|"
    r"suministro|parada|ca[ií]da del servicio|brecha|regulaci[oó]n)\b"
    r"|\b(?:sube|baja|cae|repunta|desploma)\w*\s+(?:un\s+)?\d",
    re.IGNORECASE,
)
# En el resumen solo rescata una señal material ESPECÍFICA (hecho de la
# empresa/macro). El boilerplate genérico del agregador («shares»,
# «stock», «analyst», «quarter» en la coletilla) rescataba reseñas y
# sucesos que citaban a la empresa: eso no es señal, es plantilla.
_MATERIAL_SUMMARY_SIGNAL = re.compile(
    r"\b(?:earnings|revenue|sales|profit|loss|guidance|dividend|buyback|"
    r"units sold|subscribers?|market share|acquisition|merger|takeover|"
    r"layoffs?|job cuts|lawsuit|antitrust|regulat\w*|investigat\w*|fine|"
    r"recall|production|plant|factory|supply|shutdown|halt\w*|outage|"
    r"breach|hack\w*|fed|federal reserve|inflation|interest rates?|"
    r"resultados|ingresos|ventas|beneficio|p[eé]rdidas|dividendo|"
    r"suscriptores|cuota de mercado|adquisici[oó]n|fusi[oó]n|despidos|"
    r"demanda|multa|investigaci[oó]n|producci[oó]n|f[aá]brica|suministro|"
    r"parada|ca[ií]da del servicio|brecha|regulaci[oó]n|inflaci[oó]n)\b",
    re.IGNORECASE,
)
# La muerte de un directivo sí es material; la de un tercero asociado, no.
_EXECUTIVE_SUBJECT = re.compile(
    r"\b(?:ceo|chief executive|founder|chair(?:man|woman)?|president|director general|"
    r"fundador|presidente|consejero delegado)\b",
    re.IGNORECASE,
)
# Deporte, tiempo, lotería y consumo (ofertas/viajes/vivienda): géneros que
# el proveedor asocia a la empresa patrocinadora o vendedora y que pasaban
# como material. Se comprueban ANTES del rescate genérico porque su propio
# vocabulario lo activaba («weather FORECAST», «Black Friday SALES»): solo
# rescata un hecho duro de resultados/operación, no la plantilla.
_CONSUMER_NOISE = re.compile(
    r"\b(?:wins?|won|beats?|defeats?|gana|gan[oó]|vence|venci[oó])\b[^.]{0,40}"
    r"\b(?:championship|match|game|final|league|cup|partido|t[ií]tulo|liga|copa)\b"
    r"|\b(?:scores?|scored|marca|marc[oó])\b[^.]{0,30}\b(?:goal|hat-trick|gol|goles)\b"
    r"|\bweather\s+forecast\b|\bpron[oó]stico\s+del\s+tiempo\b"
    r"|\bprevisi[oó]n\s+meteorol[oó]gica\b"
    r"|\b(?:lottery|powerball|mega\s+millions|euromillones)\b[^.]{0,40}"
    r"\b(?:numbers?|jackpot|winner|ticket|n[uú]meros?|premio|ganador)\b"
    r"|\bwinning\s+(?:lottery\s+)?numbers\b|\bn[uú]meros\s+ganadores\b"
    r"|\bloter[ií]a\b[^.]{0,40}\b(?:n[uú]meros?|premio|ganador|gordo)\b"
    r"|\bbest\s+(?:black\s+friday\s+|cyber\s+monday\s+)?deals\b"
    r"|\bdeals\s+on\b|\b\d{1,2}%\s+off\b|\bdiscounts?\s+on\b"
    r"|\bcheap\s+flights\b|\bflight\s+deals\b|\bhotel\s+deals\b"
    r"|\bvuelos\s+baratos\b|\bofertas\s+de\s+(?:vuelos|viajes|hoteles)\b"
    r"|\bdescuentos\s+en\b|\brebajas\s+de\b"
    r"|\b(?:home|house|apartment)\s+for\s+sale\b|\bhouse\s+tour\b"
    r"|\b(?:piso|casa|vivienda)\s+en\s+venta\b"
    # Deporte sin resultado: previa, alineaciones, dónde verlo y mercado de
    # fichajes del club patrocinado no son noticia de la empresa.
    r"|\b(?:alineaciones?|previa del partido|d[oó]nde ver el partido|horario y d[oó]nde ver)\b"
    r"|\b(?:match preview|starting lineups?|how to watch the (?:game|match))\b"
    r"|\bfichaje\b|\btransfer (?:news|rumours?|rumors?)\b"
    # Tiempo sin hecho operativo: alertas y temperaturas de la ciudad de la
    # sede. Un cierre de planta por tormenta rescata por _HARD_MATERIAL_SIGNAL.
    r"|\balerta (?:amarilla|naranja|roja)\b[^.]{0,40}\b(?:lluvia|nieve|viento|calor|tormentas?)\b"
    r"|\bola de (?:calor|fr[ií]o)\b|\btemperaturas?\b[^.]{0,30}\bgrados\b|\bAEMET\b"
    r"|\b(?:heat wave|winter storm) warning\b"
    r"|\b(?:rain|snow) expected\b[^.]{0,30}\b(?:weekend|today|tomorrow)\b",
    re.IGNORECASE,
)
_HARD_MATERIAL_SIGNAL = re.compile(
    r"\b(?:earnings|revenue|profit|guidance|dividend|buyback|acquisition|merger|"
    r"layoffs?|lawsuit|antitrust|recall|production|shutdown|outage|"
    r"resultados|ingresos|beneficio|dividendo|adquisici[oó]n|fusi[oó]n|despidos|"
    r"demanda|producci[oó]n|parada)\b",
    re.IGNORECASE,
)
_NONFINANCIAL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "game_entertainment_review",
        re.compile(
            r"\b(?:review|rese[ñn]a|an[aá]lisis|gameplay|walkthrough|gu[ií]a de juego)\b[^.]{0,80}"
            r"\b(?:game|videojuego|videogame|xbox|playstation|nintendo|dlc|skin|trailer|tr[aá]iler|"
            r"episode|episodio|season|temporada|movie|film|pel[ií]cula|series|serie|"
            r"restaurant|restaurante|hotel|book|libro|album|[aá]lbum|concert|concierto)\b"
            r"|\b(?:game|videojuego|videogame|xbox|playstation|nintendo)\b[^.]{0,80}"
            r"\b(?:review|rese[ñn]a|gameplay|walkthrough|trailer|tr[aá]iler|dlc|skin)\b"
            r"|\b(?:best|mejores)\s+(?:\w+\s+){0,3}(?:games|videojuegos)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "lifestyle_noise",
        re.compile(
            r"\b(?:parenting|crianza|horoscope|hor[oó]scopo|recipe|receta|diet|dieta|"
            r"fashion|moda|celebrity|famos[oa]s?|wedding|boda|divorce|divorcio|"
            r"career (?:advice|coach|tips|expert|change|pivot)|indispensable at work|"
            r"r[eé]sum[eé]|consejos de carrera|work-life balance|red carpet|alfombra roja|"
            r"dating|relationship advice|wellness tips|"
            r"conciliaci[oó]n|salary negotiation|job interview|entrevista de trabajo|"
            r"travel tips|consejos de viaje|gift guide|gu[ií]a de regalos)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "tragedy_incident_noise",
        re.compile(
            r"\b(?:dies|died|killed|dead|death|shooting|shot|murder\w*|crash\w*|accident|"
            r"fire|flood|earthquake|hurricane|tragedy|victims?|injured|hospitali[sz]ed|"
            r"stabbing|robbery|burglary|kidnapping|overdose|suicide|drowning|missing person|"
            r"muere|muri[oó]|fallece|falleci[oó]|asesin\w*|tiroteo|accidente|incendio|"
            r"inundaci[oó]n|terremoto|hurac[aá]n|tragedia|v[ií]ctimas?|heridos?|hospitalizad\w*|"
            r"apu[ñn]alamiento|atraco|robo|secuestro|sobredosis|suicidio|ahogamiento|desaparecid[oa])\b",
            re.IGNORECASE,
        ),
    ),
)


def nonfinancial_noise_reason(
    *, headline: str | None, summary: str | None = None,
) -> str | None:
    """Tema lifestyle/suceso/entretenimiento sin señal financiera: ruido.

    La señal se busca en titular+resumen: «incendio en la planta, producción
    parada» o «reseña: el juego vende 10 millones, ingresos...» entran;
    la reseña o el suceso a secas, no, aunque citen a la empresa.
    """
    text = f"{headline or ''} {summary or ''}".strip()
    if not text:
        return None
    if _CONSUMER_NOISE.search(text) and not _HARD_MATERIAL_SIGNAL.search(text):
        return "consumer_sports_weather_noise"
    # Rescate: señal fuerte en el TITULAR, o hecho material específico en
    # el resumen. El boilerplate genérico del resumen no rescata.
    if _STRONG_FINANCIAL_SIGNAL.search(headline or ""):
        return None
    if summary and _MATERIAL_SUMMARY_SIGNAL.search(summary):
        return None
    for reason, pattern in _NONFINANCIAL_PATTERNS:
        if pattern.search(text):
            if reason == "tragedy_incident_noise" and _EXECUTIVE_SUBJECT.search(text):
                return None
            return reason
    return None


LOW_QUALITY_SOURCE_MAX_MATERIALITY = 4.0
SOCIAL_SOURCE_MAX_MATERIALITY = 2.0


def _source_quality_cap(
    source_tier: str | None, source_trust_score: float | None,
) -> float | None:
    """Techo por calidad de fuente (source_hierarchy_service).

    Una fuente social/desconocida/bootstrap no puede pintar materialidad
    alta/crítica (>=7) aunque el score heredado sea 9: sin procedencia
    fiable no hay hecho material afirmable. Tier 1-5 no se capa; sin
    tier ni trust conocidos no se inventa un cap (filas legacy).
    """
    tier = (source_tier or "").strip().lower()
    if tier.startswith("tier_8") or tier == "tier_8_social":
        return SOCIAL_SOURCE_MAX_MATERIALITY
    if tier.startswith(("tier_6", "tier_7")) or tier == "tier_unknown":
        return LOW_QUALITY_SOURCE_MAX_MATERIALITY
    if source_trust_score is not None:
        try:
            trust = float(source_trust_score)
        except (TypeError, ValueError):
            return None
        if trust < 0.3:
            return SOCIAL_SOURCE_MAX_MATERIALITY
        if trust < 0.5:
            return LOW_QUALITY_SOURCE_MAX_MATERIALITY
    return None


def effective_materiality(
    score: float | None, *, headline: str | None, summary: str | None = None,
    source: str | None = None, source_tier: str | None = None,
    source_trust_score: float | None = None,
) -> float | None:
    """Materialidad servida: clickbait/ruido cap 2; genérica de mercado,
    <crítico; fuente de baja calidad, nunca alta/crítica.

    El género editorial también capa en lectura: las filas ya guardadas
    con el score inflado de antes (opinión/lista en 9, nota de analista
    por encima del hecho) discriminan sin esperar a re-ingerirlas. Las
    fuentes primarias (tier_1/2/3: regulador, empresa, transcripción)
    quedan exentas, igual que en ingesta."""
    if score is None:
        return None
    try:
        result = float(score)
    except (TypeError, ValueError):
        return None
    if result != result or result in (float("inf"), float("-inf")):
        return None
    # Escala única 0-10: una fila heredada fuera de escala (90, -3) no se
    # sirve como «90/10» ni ordena/clasifica por encima de un hecho real.
    result = max(0.0, min(10.0, result))
    if is_promotional_noise(headline=headline, text=summary or "", source=source) or nonfinancial_noise_reason(headline=headline, summary=summary):
        result = min(result, float(PROMOTIONAL_NOISE_MAX_MATERIALITY))
    elif is_generic_market_headline(headline):
        result = min(result, GENERIC_MARKET_MAX_MATERIALITY)
    genre_cap = genre_materiality_cap(headline, source_tier, source)
    if genre_cap is not None:
        result = min(result, genre_cap)
    cap = _source_quality_cap(source_tier, source_trust_score)
    if cap is not None:
        result = min(result, cap)
    return result


def news_display_rank_key(
    materiality: float | None, when, event_id: int = 0,
) -> tuple:
    """Orden de Noticias/«Para ti»/ficha: cronológico estricto.

    Auditoría 2026-12-15/17: dentro de la hora mandaba la materialidad y
    el flujo salía 14, 29, 37, 51, 39 min —el lector no podía fiarse de
    qué era lo último—. Criterio único en todas las superficies: fecha
    descendente y, a igual fecha, id descendente (la fila ingerida
    después). La materialidad se pinta por fila; no ordena. El parámetro
    se conserva por compatibilidad de firma y se ignora a propósito.
    """
    stamp = when.timestamp() if when is not None else 0.0
    return (stamp, event_id)


# --- Verificación del vínculo «sobre» en lectura (auditoría 2026-12-15) ---
# La ingesta guarda en metadata.vinculo el término que vinculó la noticia
# («alias:BlueBird», «nombre:AST SpaceMobile»). El gate de lectura lo
# aceptaba sin comprobarlo: una noticia de Aston Martin etiquetada ONDS
# por un alias que solo aparecía de pasada en el resumen salía como
# noticia de Ondas. El término debe citarse en el TITULAR para saltar el
# gate; si solo está en el resumen, manda company_is_relevant con el
# término como alias (protagonista en el lead o fuera).
def vinculo_alias_term(metadata: dict | None) -> str | None:
    """Término del vínculo «sobre» guardado en ingesta, o None."""
    vinculo = (metadata or {}).get("vinculo") or {}
    if not isinstance(vinculo, dict) or vinculo.get("tipo") != "sobre":
        return None
    via = str(vinculo.get("via") or "")
    term = via.split(":", 1)[1].strip() if ":" in via else ""
    return term or None


def headline_cites_alias_term(headline: str | None, term: str | None) -> bool:
    """El titular cita el término del alias (grafía exacta si es una
    palabra, como alias_hit; sin distinguir mayúsculas si son varias)."""
    if not headline or not term:
        return False
    flags = 0 if len(term.split()) == 1 else re.IGNORECASE
    return bool(re.search(rf"(?<![\w$]){re.escape(term)}(?![\w])", headline, flags))
