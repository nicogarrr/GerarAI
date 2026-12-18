"""Agrupación de la misma historia entre medios (portada de /api/news).

Una misma noticia llega por varios agregadores (Yahoo, Moomoo,
MarketScreener...) con titulares reescritos y a veces en distinto idioma. La
deduplicación literal (mismo titular normalizado) no los detecta y la portada
repetía la misma historia dos o tres veces.

Criterio determinista, sin LLM: solo se agrupan eventos de la MISMA empresa
(o ambos del carril macro) publicados dentro de una ventana de 48 h cuya
identidad de empresa es el ticker sin sufijo de bolsa (BN y BN.TO son la
misma empresa: con company_id la misma historia de Brookfield salía dos
veces sin agrupar, auditoría 2026-12-15) y cuya
firma de tokens del titular coincide con suficiente evidencia:

- Jaccard >= 0.50 sobre tokens de contenido, o
- contención >= 0.65 (intersección / firma menor), o
- >= 2 tokens distintivos compartidos (alfa, >= 7 caracteres, fuera del
  vocabulario financiero genérico y de los tokens de la empresa).

Para comparar en el mismo idioma se usa la traducción española cacheada del
titular cuando existe (misma procedencia: metadata del evento); si no hay,
el titular original. Cross-idioma sin traducción cacheada puede no agrupar:
se prefiere no juntar a juntar mal.

Solo lectura: las filas absorbidas no se borran ni se modifican; la fila
representante (la más reciente) declara la cobertura absorbida en
``coverage``/``coverage_count`` para que la UI pueda mostrar "N fuentes".

La identidad es transitiva: una copia absorbida sigue identificando a su
historia (su URL canónica, su titular literal y su firma). Sin eso, una
tercera copia idéntica a la absorbida —o reescrita desde ella, ya lejos
del titular representante— no casaba con el representante y la misma
historia volvía a pintarse como fila nueva.

El cierre transitivo también funde grupos ya visibles: una copia puente
puede casar con dos grupos a la vez (p. ej. la URL canónica de uno y el
titular literal o la firma del otro, porque cada reescritura se alejó en
una dirección distinta). Absorberla solo en el primer grupo dejaba el
segundo pintado como historia duplicada; al detectar el puente, los
grupos casados se funden en el primero insertado (la copia más reciente
en el barrido cronológico) y la cobertura e identidad de los demás pasa
a ese grupo. Solo se funde lo que la copia puente casa con las reglas de
siempre: dos historias que no casan entre sí ni con un puente común
siguen separadas.

La identidad exacta por URL canónica además NO lleva ámbito de empresa ni
de carril: el mismo artículo atribuido a dos tickers (historia de dos
empresas ingerida una vez por empresa) o servido en macro y en empresa es
el mismo artículo, y limitar la URL a la clave (empresa, carril) lo
pintaba dos veces en «Todas»/«Para ti» —el dedupe del frontend solo lo
cazaba si ambas copias caían en la misma página—. Titular literal, firma
y ráfaga wire sí conservan el ámbito: son similitud, y entre empresas
distintas un titular plantilla («sube la previsión trimestral…») no es la
misma historia.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit

from app.models import Company, NewsEvent
from app.services.english_frequent_words import FREQUENT_ENGLISH_WORDS
from app.services.news_headline_translation import display_translation, original_headline

WINDOW = timedelta(hours=48)
# Cross-ticker/carril: la misma historia de dos empresas (p. ej. un acuerdo
# ASTS/AT&T) se ingiere una vez por ticker con URL y titular reescritos por
# fuente; limitar la firma al ámbito de empresa la pintaba una vez por
# ticker. Fuera de ámbito solo casa evidencia fuerte (ver _cross_matches):
# titular literal con tokens distintivos o firma casi contenida con >=3
# distintivos compartidos, dentro de 7 días. Una plantilla genérica
# («sube tras resultados») no tiene distintivos y sigue separada.
CROSS_WINDOW = timedelta(days=7)
CROSS_MIN_DISTINCTIVE = 3
CROSS_CONTAINMENT_MIN = 0.75
JACCARD_MIN = 0.50
CONTAINMENT_MIN = 0.65
MIN_SIGNATURE_TOKENS = 3
MIN_SHARED_DISTINCTIVE = 2

_STOPWORDS = {
    # inglés
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with", "as", "at", "by",
    "from", "over", "after", "amid", "says", "said", "say", "report", "reports", "reported",
    "its", "it", "is", "are", "was", "were", "be", "been", "has", "have", "had", "will",
    "would", "could", "can", "may", "might", "new", "now", "this", "that", "these", "those",
    "his", "her", "their", "our", "your", "per", "via", "into", "than", "then", "when",
    "while", "what", "which", "who", "how", "why", "not", "no", "up", "out", "off", "about",
    "against", "between", "under", "again", "here", "there", "all", "any", "both", "each",
    "more", "most", "other", "others", "some", "such", "only", "own", "same", "so", "too",
    "very", "just", "but", "if", "because", "until", "also", "us", "we", "you", "they",
    "them", "he", "she", "do", "does", "did", "don",
    # español
    "el", "la", "los", "las", "un", "una", "unos", "unas", "de", "del", "al", "y", "o",
    "en", "con", "por", "para", "que", "se", "su", "sus", "es", "son", "fue", "han", "ha",
    "como", "tras", "ante", "segun", "mas", "ya", "si", "este", "esta", "estos", "estas",
    "ese", "esa", "lo", "le", "les", "mi", "tu", "nos", "me", "te", "ser", "estar", "hace", "desde", "hasta", "donde", "cuando", "quien", "cual", "cuales", "esto", "eso",
}


def _stem(token: str) -> str:
    """Plural ligero para reescrituras sindicadas (jumps/jump, beats/beat).

    Solo la -s final de tokens largos que no acaban en -ss/-us/-is
    (business, status, analysis no se tocan)."""
    if len(token) > 4 and token.endswith("s") and not token.endswith(("ss", "us", "is")):
        return token[:-1]
    return token


# Vocabulario financiero genérico: no distingue una historia de otra.
_GENERIC_FINANCE = {
    "earnings", "revenue", "shares", "stock", "stocks", "price", "target", "rating",
    "ratings", "upgrade", "upgrades", "downgrade", "downgrades", "analyst", "analysts",
    "market", "markets", "investor", "investors", "guidance", "profit", "profits",
    "quarter", "quarterly", "results", "growth", "outlook", "forecast", "dividend",
    "buyback", "stake", "position", "holdings", "bolsa", "acciones", "mercado",
    "mercados", "resultados", "beneficio", "beneficios", "dividendo", "compra",
    "venta", "recomendacion", "analistas", "precio", "objetivo", "titulos", "valores",
    "inversores", "inversion", "crecimiento", "prevision", "trimestre", "trimestral",
    # Vocabulario de medio/prensa: nombra el soporte, no la historia. Sin
    # esto, «historia enlazada portada» contaba como 3 tokens distintivos
    # y el cross-ticker fundía dos historias distintas enlazadas a la
    # portada del mismo medio (raíz sin parámetros, que no identifica).
    "historia", "historias", "portada", "enlazada", "enlazado", "distinta",
    "distinto", "noticia", "noticias", "titular", "titulares", "prensa",
    "headline", "headlines", "article", "articles",
}
# La firma ya viene singularizada (_stem): sin las formas stemmed, el
# genérico en plural («earnings» -> «earning», «resultados» -> «resultado»,
# «holdings» -> «holding») escapaba de este filtro y contaba como token
# distintivo, juntando historias distintas que solo comparten vocabulario
# financiero común. Se conservan también las formas sin singularizar para
# los llamadores que comparan tokens crudos.
_GENERIC_FINANCE |= {_stem(token) for token in _GENERIC_FINANCE}

_TOKEN_RE = re.compile(r"[a-z0-9]+")

# Ruido de sindicación: la misma nota de agencia sale en cada medio con su
# coletilla («- Reuters», «| Yahoo Finance»), el paréntesis bursátil
# («(NYSE: BABA)»), el cashtag y prefijos de redacción («UPDATE 2-»,
# «BREAKING:»). Sin retirarlo, la firma de cada copia difiere en esos
# tokens y el Jaccard caía bajo el umbral: BABA salía duplicada en
# portada (auditoría 2026-12-15). Solo se retira la coletilla cuando el
# segmento final es un medio conocido o lleva vocabulario de medio; un
# subtítulo real tras el guion se conserva.
_PUBLISHER_SUFFIX = re.compile(
    r"\s*(?:[-|–—:]\s*)(?:reuters|bloomberg|associated press|ap news|afp|efe|"
    r"yahoo finance|yahoo|marketwatch|barrons|cnbc|wsj|wall street journal|"
    r"financial times|ft\.com|investing\.com|seeking alpha|motley fool|"
    r"benzinga|globenewswire|business wire|pr newswire|accesswire|"
    r"marketbeat|zacks|tipranks|stocktwits|tradingview|moomoo|"
    r"marketscreener|europa press|expansion|cinco dias|el economista|"
    r"[\w. ]{0,30}\b(?:news|finance|journal|times|post|wire|press|media)\b)"
    r"\s*$",
    re.IGNORECASE,
)
_EXCHANGE_PAREN = re.compile(
    r"\(\s*(?:NYSE|NASDAQ|AMEX|BME|LSE|EPA|ETR|MCE)\s*:\s*[A-Z0-9.\-]{1,10}\s*\)",
    re.IGNORECASE,
)
_CASHTAG = re.compile(r"\$[A-Za-z]{1,6}(?:\.[A-Za-z]{1,2})?\b")
_EDITORIAL_PREFIX = re.compile(
    r"^\s*(?:update\s*\d*|breaking|exclusive|urgent|alert|flash)\s*[-:–—]\s*",
    re.IGNORECASE,
)
_SYNDICATION_TOKENS = {
    "reuters", "bloomberg", "nyse", "nasdaq", "amex", "update", "updated",
    "breaking", "exclusive", "percent", "pct",
}


def strip_syndication_noise(text: str) -> str:
    """Titular sin coletilla de medio, paréntesis bursátil ni prefijo editorial."""
    out = _EDITORIAL_PREFIX.sub("", text or "")
    out = _EXCHANGE_PAREN.sub(" ", out)
    out = _CASHTAG.sub(" ", out)
    # Dos pasadas: «... - Reuters - Yahoo Finance» (agregador sobre agencia).
    for _ in range(2):
        stripped = _PUBLISHER_SUFFIX.sub("", out).strip()
        if stripped == out.strip():
            break
        out = stripped
    return out


def _normalize(text: str) -> str:
    folded = unicodedata.normalize("NFD", text.casefold())
    stripped = "".join(ch for ch in folded if unicodedata.category(ch) != "Mn")
    return stripped


def _company_tokens(ticker: str | None, company: Company | None) -> set[str]:
    tokens: set[str] = set()
    if ticker:
        # El ticker con punto se tokeniza partido en el titular («BRK.B» ->
        # brk + b): sin partirlo, esos tokens entraban en la firma y la
        # copia con prefijo de ticker no agrupaba con la que no lo trae.
        normalized = _normalize(ticker)
        tokens.add(normalized)
        tokens.update(_TOKEN_RE.findall(normalized))
        tokens.add(normalized.replace(".", ""))
    name = company.name if company else None
    if name:
        for token in _TOKEN_RE.findall(_normalize(name)):
            tokens.add(token)
    return tokens


def best_text(event: NewsEvent) -> str:
    """Texto de comparación: traducción española cacheada si existe; si no, titular original."""
    cached = display_translation(event)
    if cached and isinstance(cached.get("text"), str) and cached["text"].strip():
        return cached["text"]
    return original_headline(event)


def signature(text: str, company_tokens: set[str]) -> set[str]:
    """Tokens de contenido del titular: sin stopwords ni tokens de la empresa.

    Las cifras de un dígito se conservan: son la identidad que separa
    «informe 1» de «informe 2» en la guarda de cifras distintas de
    same_story, y sin ellas la plantilla plegaba hechos distintos."""
    return {
        _stem(token)
        for token in _TOKEN_RE.findall(_normalize(strip_syndication_noise(text)))
        if token not in _STOPWORDS and token not in company_tokens
        and token not in _SYNDICATION_TOKENS
        and (len(token) > 1 or token.isdigit())
    }


def distinctive(tokens: set[str]) -> set[str]:
    """Tokens raros (largos, alfabéticos, fuera del vocabulario financiero genérico)."""
    return {
        token
        for token in tokens
        if token.isalpha() and len(token) >= 7 and token not in _GENERIC_FINANCE
    }


def same_story(
    sig_a: set[str], sig_b: set[str], date_a: datetime, date_b: datetime,
) -> bool:
    """Regla de agrupación: ventana de 48 h y evidencia de solape suficiente."""
    if abs(date_a - date_b) > WINDOW:
        return False
    if len(sig_a) < MIN_SIGNATURE_TOKENS or len(sig_b) < MIN_SIGNATURE_TOKENS:
        return False
    # Cifras distintas en el titular = hechos distintos (precio
    # objetivo 110 frente a 95): la plantilla compartida no los funde.
    numbers_a = {token for token in sig_a if token.isdigit()}
    numbers_b = {token for token in sig_b if token.isdigit()}
    if numbers_a and numbers_b and not (numbers_a & numbers_b):
        return False
    shared = sig_a & sig_b
    if not shared:
        return False
    jaccard = len(shared) / len(sig_a | sig_b)
    if jaccard >= JACCARD_MIN:
        return True
    containment = len(shared) / min(len(sig_a), len(sig_b))
    if containment >= CONTAINMENT_MIN:
        return True
    return len(distinctive(sig_a) & distinctive(sig_b)) >= MIN_SHARED_DISTINCTIVE


def exact_key(text: str) -> str:
    """Titular normalizado (minúsculas sin tildes, espacios colapsados).

    Dos filas con el mismo titular literal son la misma noticia re-publicada
    aunque la firma tenga menos de MIN_SIGNATURE_TOKENS tokens (titulares de
    una o dos palabras, donde la regla de solape no aplica).
    """
    return " ".join(
        _stem(token)
        for token in _TOKEN_RE.findall(_normalize(strip_syndication_noise(text)))
        if token not in _SYNDICATION_TOKENS
    )


def content_key(event: NewsEvent) -> str:
    """Identidad por contenido: resumen/cuerpo normalizado con sustancia.

    La nota sindicada llega con titular reescrito, otra URL, otro ticker
    atribuido y días después, pero el mismo cuerpo (duplicados FirstNet
    en ASTS): el titular ya no casa y la ventana de 48 h ya pasó. Igual
    que la URL, el cuerpo exacto (>=10 palabras) es identidad, no
    similitud: casa sin ámbito de empresa/carril ni ventana. Se retira
    el titular pegado delante (legacy title+summary) y se guarda el
    hash, no el texto. Un resumen genérico corto no identifica nada.
    """
    normalized = exact_key(event.summary or "")
    headline = exact_key(original_headline(event))
    if headline and normalized.startswith(headline + " "):
        normalized = normalized[len(headline) + 1:]
    if len(normalized) < 60 or len(normalized.split()) < 10:
        return ""
    return hashlib.sha256(normalized.encode()).hexdigest()


def content_tokens(event: NewsEvent) -> set[str]:
    """Tokens del cuerpo para contención: la nota sindicada truncada por
    un agregador conserva casi todos los tokens del resumen aunque el
    hash exacto ya no case (duplicados FirstNet/NVDA con copia cortada).
    Sin stopwords ni titular pegado delante."""
    normalized = exact_key(event.summary or "")
    headline = exact_key(original_headline(event))
    if headline and normalized.startswith(headline + " "):
        normalized = normalized[len(headline) + 1:]
    return {
        token for token in normalized.split()
        if len(token) > 2 and token not in _STOPWORDS
    }


def _content_containment_matches(member_event: NewsEvent, event: NewsEvent) -> bool:
    """Cuerpo casi idéntico (truncado/reescrito leve) dentro de 7 días.

    Contención >= 0,90 sobre el cuerpo menor con sustancia (>=20
    tokens): el boilerplate compartido entre notas distintas queda muy
    por debajo. Espejo del criterio frontend (news-display)."""
    if abs(member_event.date - event.date) > CROSS_WINDOW:
        return False
    numbers_a = {tok for tok in exact_key(original_headline(member_event)).split() if tok.isdigit()}
    numbers_b = {tok for tok in exact_key(original_headline(event)).split() if tok.isdigit()}
    if numbers_a and numbers_b and not (numbers_a & numbers_b):
        return False
    tokens_a = content_tokens(member_event)
    tokens_b = content_tokens(event)
    if min(len(tokens_a), len(tokens_b)) < 20:
        return False
    shared = len(tokens_a & tokens_b)
    return shared / min(len(tokens_a), len(tokens_b)) >= 0.90


# Identidad canónica por URL (auditoría 2026-12-17): la misma nota
# re-ingerida con el titular reescrito o traducido no casaba ni exact_key
# ni la firma y salía dos veces en la ficha. La URL del artículo sí es
# identidad: mismo host+path (sin esquema ni barra final) y mismos
# parámetros con significado; los de seguimiento (utm_*, fbclid, ref…)
# no distinguen una copia de otra. La presentación tampoco: el mismo
# artículo servido como www./m./mobile./amp., con sufijo de formato
# (/amp, .amp, .html, /index.html) o con el path percent-encoded es el
# mismo artículo, y cada variante sin normalizar re-entraba como fila
# nueva con el titular reescrito. La raíz del dominio sin parámetros no
# identifica ningún artículo y devuelve ""; con parámetro identificador
# (WordPress ?p=123) sí identifica, como ya hacía el espejo frontend.
_TRACKING_PARAMS = frozenset({
    "fbclid", "gclid", "dclid", "msclkid", "ref", "ref_src", "source",
    "cmpid", "icid", "mc_cid", "mc_eid", "_ga", "output", "outputtype",
    "amp", "amp_markup", "guccounter", "guce_referrer",
    "guce_referrer_sig", "soc_src", "soc_trk",
})


# Subdominios de presentación del mismo medio: no distinguen artículos.
_PRESENTATION_SUBDOMAINS = ("www.", "m.", "mobile.", "amp.")
# Sufijos de formato del mismo artículo (en bucle: «/amp.html» -> «/amp»
# -> «»). Solo al final del path; un slug que contenga «amp» no se toca.
_FORMAT_SUFFIX = re.compile(r"/(?:amp|index\.html?)$|\.(?:amp|html?)$", re.IGNORECASE)


def canonical_url_key(url: str | None) -> str:
    """Clave canónica de artículo para deduplicar, o "" si no identifica."""
    if not url or not str(url).strip():
        return ""
    try:
        parsed = urlsplit(str(url).strip())
    except ValueError:
        return ""
    host = (parsed.hostname or "").lower()
    # En bucle: «www.m.example.com» es la misma presentación que «example.com».
    stripped = True
    while stripped:
        stripped = False
        for prefix in _PRESENTATION_SUBDOMAINS:
            # Solo si queda un dominio registrable (con punto): «m.com»
            # es un dominio, no la presentación móvil de «com».
            if host.startswith(prefix) and "." in host[len(prefix):]:
                host = host[len(prefix):]
                stripped = True
    if not host:
        return ""
    # Percent-encoding es presentación: «/noticia%20uno» == «/noticia uno»
    # (el espejo frontend ya decodificaba; sin esto divergían).
    path = re.sub(r"/{2,}", "/", unquote(parsed.path or "/"))
    path = path.rstrip("/")
    while True:
        without_suffix = _FORMAT_SUFFIX.sub("", path).rstrip("/")
        if without_suffix == path:
            break
        path = without_suffix
    params = sorted(
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.lower().startswith("utm_")
        and key.lower() not in _TRACKING_PARAMS
    )
    query = urlencode(params)
    if not path:
        # Raíz: sin parámetros es la portada del medio (no identifica);
        # con parámetro identificador (?p=123) sí es un artículo.
        return f"{host}/?{query}" if query else ""
    return f"{host}{path}" + (f"?{query}" if query else "")


# Sufijos de bolsa: BN.TO y BN son la misma empresa a efectos de
# historia (mismo criterio que alert_triage._company_key). La clase de
# acción (BRK.B) no es sufijo de esta lista y no se toca.
_EXCHANGE_SUFFIXES = frozenset({
    "MC", "L", "DE", "PA", "AS", "MI", "SW", "VI", "BR", "LS", "IR",
    "HE", "OL", "ST", "CO", "TO", "AX", "HK", "T", "KS", "SA", "MX",
    "BA", "SN", "F", "BE", "MU", "SG", "DU", "HA", "PR", "WA", "AT",
})


def company_key(company: Company | None):
    """Identidad de empresa para agrupar: ticker base, no fila Company."""
    if company is None:
        return None
    ticker = (company.ticker or "").strip().upper().lstrip("$")
    if ticker:
        base, dot, suffix = ticker.rpartition(".")
        if dot and base and suffix in _EXCHANGE_SUFFIXES:
            ticker = base
        return ticker
    return company.id


@dataclass
class StoryMember:
    """Copia absorbida: conserva su identidad para casar copias posteriores
    de la misma historia que ya no se parecen al representante."""

    event: NewsEvent
    signature: set[str]
    text_key: str
    url_key: str
    wire_key: tuple | None
    content_key: str | None = None
    # Empresa a la que se atribuyó ESTA copia: la misma historia llega
    # atribuida a dos empresas (socios de un acuerdo) y al absorberla
    # su atribución no puede desaparecer tras la del representante.
    company: Company | None = None


@dataclass
class StoryGroup:
    """Una historia en portada: evento representante + cobertura absorbida."""

    event: NewsEvent
    company: Company | None
    signature: set[str]
    text_key: str
    url_key: str = ""
    content_key: str | None = None
    coverage: list[dict] = field(default_factory=list)
    members: list[StoryMember] = field(default_factory=list)
    # True cuando una copia puente fundió este grupo en otro ya visible:
    # su cobertura e identidad viven en el grupo destino y esta fila ya
    # no debe pintarse (la ruta la retira de las filas visibles).
    merged: bool = False

    @property
    def key(self) -> tuple:
        lane = (self.event.metadata_ or {}).get("news_lane")
        return (company_key(self.company), "macro" if lane == "macro" else "empresa")


def coverage_entry(event: NewsEvent, company: Company | None) -> dict:
    """Cobertura declarada de una copia absorbida, con su atribución:
    fuente/URL/titular y el ticker al que esa copia atribuía la
    historia (puede ser el socio del acuerdo, no el representante)."""
    return {
        "source": event.source,
        "url": event.url,
        "title": original_headline(event),
        "ticker": company.ticker if company is not None else None,
    }


def absorb(
    group: StoryGroup, event: NewsEvent, sig: set[str] | None = None,
    company: Company | None = None,
) -> None:
    """Añade un evento absorbido a la cobertura del grupo (fuente + URL visibles)
    y registra su identidad (URL/titular/firma) como miembro del grupo.
    ``company`` es la atribución de esta copia; sin ella se asume la del
    grupo (llamadores de una sola empresa, p. ej. novedades de ficha)."""
    member_company = company if company is not None else group.company
    group.coverage.append(coverage_entry(event, member_company))
    group.members.append(StoryMember(
        event=event,
        signature=sig if sig is not None else event_signature(event, member_company),
        text_key=exact_key(original_headline(event)),
        url_key=canonical_url_key(event.url),
        wire_key=_wire_burst_key(event, member_company),
        content_key=content_key(event),
        company=member_company,
    ))


def _merge_group_into(primary: StoryGroup, secondary: StoryGroup) -> None:
    """Funde un grupo ya visible en otro (cierre transitivo por puente).

    El representante secundario y sus copias absorbidas pasan a la
    cobertura del primario y su identidad (URL/titular/firma/wire) queda
    registrada como miembros: una copia posterior idéntica a cualquiera
    de ellos sigue casando con la historia fundida. El secundario queda
    marcado ``merged`` y vacío para que ninguna superficie lo pinte ni
    cuente su cobertura dos veces."""
    if primary is secondary or secondary.merged:
        return
    primary.coverage.append(coverage_entry(secondary.event, secondary.company))
    primary.coverage.extend(secondary.coverage)
    primary.members.append(StoryMember(
        event=secondary.event,
        signature=secondary.signature,
        text_key=secondary.text_key,
        url_key=secondary.url_key or canonical_url_key(secondary.event.url),
        wire_key=_wire_burst_key(secondary.event, secondary.company),
        content_key=secondary.content_key or content_key(secondary.event),
        company=secondary.company,
    ))
    primary.members.extend(secondary.members)
    secondary.coverage = []
    secondary.members = []
    secondary.merged = True


# Ráfagas multilingües de agencia: la misma nota de prensa sale en varios
# idiomas con el mismo emisor en el mismo minuto (medido en prod 3-dic-2026:
# Business Wire publicó «Think on Your Feet/Jazz» en 6 idiomas con dos
# timestamps exactos, 20:14:00 x4 y 20:27:00 x2, y la firma por tokens no
# los agrupaba: entre idiomas solo sobreviven marcas cortas, <7 chars).
# Empresa + fuente + minuto es cita inequívoca de la misma historia; fuera
# de ese trio el riesgo de juntar historias distintas es real (ráfaga de
# titulares distintos del mismo wire), así que la regla no se relaja.
# Fuentes excluidas (normalizadas a mayúsculas): SEC* acepta varios forms
# distintos de la misma empresa en el mismo minuto (y guarda la fecha a
# medianoche; «sec»/«SEC EDGAR» son el mismo emisor) y «manual»/«seed» son
# entradas humanas o de siembra, no ráfagas de agencia.
_WIRE_BURST_EXCLUDED_SOURCES = frozenset({"MANUAL", "SEED", "TEST", "DUMMY", "PLACEHOLDER"})

# Y al revés: la ráfaga mismo-minuto solo es cita inequívoca cuando el emisor
# es una AGENCIA de notas de prensa, la única que republica la misma nota en N
# idiomas en el mismo minuto (caso medido: Business Wire). Un medio genérico
# (un periódico local, un agregador) sí publica DOS historias distintas de la
# misma empresa en el mismo minuto — gate roja 3-dic-2026: «NVDA NVIDIA
# unveils new Blackwell chip» y «Chipmakers rally on export news» (fuente
# «rss», mismo minuto) se fundían y la portada escondía una historia real.
# Comparación normalizada: mayúsculas y solo alfanuméricos («PR Newswire» ==
# «PRNewswire»).
_WIRE_BURST_SOURCES = frozenset({
    "BUSINESSWIRE", "GLOBENEWSWIRE", "PRNEWSWIRE", "ACCESSWIRE",
    "NEWSFILE", "EINPRESSWIRE", "PRWEB", "ICROWDNEWSWIRE", "RELEASEWIRE",
    "SEND2PRESS", "OPENPR", "CISION", "EQSNEWS", "NOTIFIED",
})


def _normalized_source(source: str) -> str:
    return "".join(ch for ch in source.upper() if ch.isalnum())


# Detector «titular claramente inglés» para el guard de la ráfaga. Iterado
# contra los 65 grupos del dry-run de prod (3-dic-2026) y la ráfaga real de
# Business Wire (Think on Your Feet/Jazz, 6 idiomas):
# - >= 2 stopwords de alta precisión: dejaba vivos 12/15 grupos FP (los
#   titulares telegráficos de agencia no usan stopwords).
# - Solo fracción de vocabulario frecuente (top-9.884, google-10k de #6784):
#   pinta de inglés traducciones reales, porque el vocabulario corto colisiona
#   entre idiomas («un», «de», «por», «par», «coach», «communication» están
#   en la lista inglesa) y una marca inglesa infla los hits.
# Versión medida: fracción >= 0,5 sobre tokens alfabéticos (>= 4, sin tokens
# de la empresa) Y menos de 2 marcadores claramente NO ingleses. Con eso:
# 15/15 grupos FP del dry-run quedan separados y 5/5 traducciones fusionan,
# y la ráfaga Think/Jazz original sigue fusionando.
_EN_DENSE_MIN_TOKENS = 4
_EN_DENSE_MIN_FRACTION = 0.5

# Palabras-función frecuentes de otros idiomas. Hacen falta >= 2 marcadores
# para descartar el inglés: un titular inglés con «Las Vegas» marca 1, una
# traducción real marca 2 o más.
# - Romance (es/fr/it/pt): casi no aparecen como tokens sueltos en titulares
#   ingleses («de», «un», «por», «la»...); no se filtran aunque google-10k
#   las contenga como ruido. «come»/«per»/«son»/«plus»/«on» quedan fuera:
#   son inglés corriente (reserva A3-2 de la auditoría).
# - Germánicas y eslavas (de/nl/hu/pl/cs/...): colisionan con inglés
#   corriente («in», «over», «die», «van», «pan», «hat»), así que solo
#   marcan cuando el token NO es inglés frecuente (reserva A3-2).
_NON_EN_MARKERS_ROMANCE = frozenset({
    # español
    "de", "el", "la", "los", "las", "un", "una", "unos", "unas", "del", "que",
    "con", "por", "para", "sus", "es", "este", "esta", "estos", "estas",
    "ese", "esa", "tras", "ante", "segun", "mas", "hace", "desde", "hasta",
    "donde", "cuando", "quien", "cual", "cuales", "pero", "tambien", "muy",
    "sobre", "entre", "nos", "su", "como", "ya",
    # francés
    "le", "les", "des", "une", "et", "est", "dans", "du", "au", "aux", "ce",
    "cet", "cette", "ces", "qui", "quoi", "dont", "ou", "avec", "sans",
    "sous", "chez", "vers", "pour", "pas", "tout", "tous", "toute", "toutes",
    "ses", "sa", "mon", "ma", "mes", "leur", "leurs", "nous", "vous", "il",
    "elle", "ils", "elles", "ne", "se", "fait", "etre", "sont", "ont", "sur",
    # italiano
    "lo", "gli", "che", "alla", "nella", "delle", "degli", "dello",
    "sul", "sulla", "nel", "nelle", "dai", "dei", "di", "da", "uno",
    "questo", "questa", "quello", "quella", "sono", "anche", "piu", "molto",
    "dove", "quando",
    # portugués
    "uma", "das", "dos", "nas", "pelo", "pela", "mais", "menos", "muito",
    "muita", "isto", "isso", "aquilo", "seu", "sua", "seus", "suas", "dele",
    "dela", "eles", "elas", "voce", "tambem", "onde", "entao", "assim",
    "depois", "antes",
})
_NON_EN_MARKERS_OTHER = frozenset(
    word
    for word in {
        # alemán
        "der", "die", "das", "den", "dem", "ein", "eine", "einer", "einem",
        "einen", "und", "ist", "im", "zu", "mit", "fur", "auf", "von", "als",
        "auch", "sich", "nicht", "nach", "wie", "vor", "uber", "unter",
        "zwischen", "gegen", "ohne", "bei", "aus", "zum", "zur", "vom",
        "beim", "wir", "sie", "ich", "ja", "nein", "kein", "keine", "wird",
        "werden", "wurde", "sind", "hat", "haben",
        # neerlandés
        "het", "een", "van", "voor", "met", "zijn", "deze", "dit", "dat",
        "ook", "aan", "bij", "uit", "over", "onder", "tussen", "tegen",
        "zonder", "naar", "door", "om", "nu", "nog", "wel", "niet", "wordt",
        "worden", "heeft", "hebben", "zij", "wij", "hun",
        # húngaro / polaco / checo / eslovaco
        "az", "egy", "hogy", "nem", "meg", "csak", "mar", "oraz", "nie",
        "jest", "dla", "pod", "nad", "przy", "przez", "tym", "tego",
        "ale", "tak", "juz", "pan", "pani", "jako", "byc", "maja", "som",
        "bol", "bola",
    }
    if word not in FREQUENT_ENGLISH_WORDS
)
_NON_EN_MARKERS = _NON_EN_MARKERS_ROMANCE | _NON_EN_MARKERS_OTHER


def _english_dense(text: str, company_tokens: set[str]) -> bool:
    tokens = [
        token
        for token in _TOKEN_RE.findall(_normalize(text))
        if token.isalpha() and len(token) >= 2 and token not in company_tokens
    ]
    if len(tokens) < _EN_DENSE_MIN_TOKENS:
        return False
    if sum(1 for token in tokens if token in _NON_EN_MARKERS) >= 2:
        return False
    hits = sum(1 for token in tokens if token in FREQUENT_ENGLISH_WORDS)
    return hits / len(tokens) >= _EN_DENSE_MIN_FRACTION


def _wire_pair_allowed(text_a: str, text_b: str, company_tokens: set[str]) -> bool:
    """La ráfaga mismo-minuto existe para juntar TRADUCCIONES de la misma nota
    de prensa; una agencia publica como mucho una versión inglesa de cada
    nota, así que dos titulares ambos claramente ingleses y sin solape de
    firma son dos notas distintas."""
    return not (
        _english_dense(text_a, company_tokens) and _english_dense(text_b, company_tokens)
    )


def _wire_burst_key(event: NewsEvent, company: Company | None) -> tuple | None:
    """(empresa, fuente, minuto) de una posible ráfaga multilingüe, o None.

    Guardas (NO-FAV A5, 3-dic-2026):
    - solo con empresa atribuida y NUNCA en el carril macro (con o sin
      empresa): allí el mismo minuto y fuente sí junta historias distintas;
    - la fecha tiene que ser DE PUBLICACIÓN (date_source == "source") en el
      evento: con «ingested_at_fallback» o «gdelt_first_seen» todo lo que un
      feed trae en la misma pasada comparte minuto y titulares sin relación
      quedarían ocultos tras «N fuentes». En ``find``/``add`` se exige en
      AMBOS extremos (la clave es None si falta en cualquiera).
    """
    if company is None:
        return None
    metadata = event.metadata_ or {}
    if metadata.get("news_lane") == "macro":
        return None
    if metadata.get("date_source") != "source":
        return None
    source = (event.source or "").strip()
    normalized = source.upper()
    if not source or normalized in _WIRE_BURST_EXCLUDED_SOURCES or normalized.startswith("SEC"):
        return None
    collapsed = _normalized_source(source)
    if collapsed not in _WIRE_BURST_SOURCES:
        return None
    return (company_key(company), collapsed, event.date.replace(second=0, microsecond=0))


def _member_matches(
    member_event: NewsEvent,
    member_signature: set[str],
    member_text_key: str,
    member_url_key: str,
    member_wire_key: tuple | None,
    member_content_key: str = "",
    *,
    event: NewsEvent,
    company: Company | None,
    sig: set[str],
    text_key: str,
    url_key: str,
    wire_key: tuple | None,
    content_key_value: str = "",
) -> bool:
    """¿El candidato es la misma historia que este miembro del grupo?

    Mismas reglas que contra el representante, con la fecha/titular/URL
    DEL MIEMBRO: la ventana de 48 h se mide contra la copia absorbida,
    no contra la fila visible."""
    # Misma URL canónica = mismo artículo, aunque el titular venga
    # reescrito/traducido o re-ingerido fuera de la ventana de 48 h.
    if url_key and url_key == member_url_key:
        return True
    # Mismo cuerpo exacto = misma nota sindicada, aunque cambien titular,
    # URL, ticker atribuido y fecha (identidad, como la URL).
    if content_key_value and content_key_value == member_content_key:
        return True
    if _content_containment_matches(member_event, event):
        return True
    # Titular literal con sustancia republicado días después (misma
    # fuente o agregador): identidad dentro de 7 días, como el cruce
    # entre tickers. El titular corto/plantilla conserva 48 h: puede
    # ser el hecho recurrente de la semana siguiente.
    if text_key and member_text_key == text_key:
        apart = abs(member_event.date - event.date)
        if apart <= WINDOW or (apart <= CROSS_WINDOW and len(text_key.split()) >= 4):
            return True
    # Sin tokens compartidos same_story es False siempre: no gastar la
    # comparación en cada miembro de cada grupo candidato.
    if member_signature & sig and same_story(member_signature, sig, member_event.date, event.date):
        return True
    return (
        wire_key is not None
        and member_wire_key == wire_key
        and _wire_pair_allowed(
            original_headline(member_event), original_headline(event),
            _company_tokens(company.ticker if company else None, company),
        )
    )


def _group_matches(
    group: StoryGroup,
    *,
    event: NewsEvent,
    company: Company | None,
    sig: set[str],
    text_key: str,
    url_key: str,
    wire_key: tuple | None,
    content_key_value: str = "",
) -> bool:
    """Representante o cualquier copia absorbida: identidad transitiva."""
    if _member_matches(
        group.event, group.signature, group.text_key,
        group.url_key or canonical_url_key(group.event.url),
        _wire_burst_key(group.event, group.company),
        group.content_key or content_key(group.event),
        event=event, company=company, sig=sig,
        text_key=text_key, url_key=url_key, wire_key=wire_key,
        content_key_value=content_key_value,
    ):
        return True
    return any(
        _member_matches(
            member.event, member.signature, member.text_key,
            member.url_key, member.wire_key,
            member.content_key or content_key(member.event),
            event=event, company=company, sig=sig,
            text_key=text_key, url_key=url_key, wire_key=wire_key,
            content_key_value=content_key_value,
        )
        for member in group.members
    )


def _cross_member_matches(member_event, member_signature, member_text_key, *, event, sig, text_key) -> bool:
    """Evidencia fuerte fuera del ámbito de empresa/carril.

    La firma de cada copia quita los tokens de SU empresa atribuida, así
    que la copia ASTS y la copia AT&T de un acuerdo no comparten firma
    completa: se exige contención alta y >=3 tokens distintivos (raros,
    fuera del vocabulario financiero genérico) compartidos, o titular
    literal con >=2 distintivos. Dos historias plantilla de empresas
    distintas comparten vocabulario genérico, no distintivos, y no casan.
    """
    if abs(member_event.date - event.date) > CROSS_WINDOW:
        return False
    if text_key and member_text_key == text_key and len(distinctive(sig)) >= 2:
        return True
    if len(sig) < MIN_SIGNATURE_TOKENS or len(member_signature) < MIN_SIGNATURE_TOKENS:
        return False
    shared = sig & member_signature
    if len(distinctive(sig) & distinctive(member_signature)) < CROSS_MIN_DISTINCTIVE:
        return False
    return len(shared) / min(len(sig), len(member_signature)) >= CROSS_CONTAINMENT_MIN


def _group_cross_matches(group, *, event, sig, text_key) -> bool:
    """Cross-ticker contra representante o copia absorbida (transitivo)."""
    if _cross_member_matches(group.event, group.signature, group.text_key, event=event, sig=sig, text_key=text_key):
        return True
    return any(
        _cross_member_matches(m.event, m.signature, m.text_key, event=event, sig=sig, text_key=text_key)
        for m in group.members
    )


def _group_url_matches(group: StoryGroup, url_key: str) -> bool:
    """Identidad exacta por URL contra representante o copia absorbida,
    sin ámbito de empresa/carril: el mismo artículo atribuido a otro
    ticker (o servido en macro y en empresa) es el mismo artículo."""
    if not url_key:
        return False
    representative_url = group.url_key or canonical_url_key(group.event.url)
    return url_key == representative_url or any(
        member.url_key == url_key for member in group.members
    )


def _group_content_matches(
    group: StoryGroup, body_key: str, event: NewsEvent | None = None,
) -> bool:
    """Identidad por cuerpo contra representante o absorbida, sin ámbito
    de empresa/carril (como la URL): hash exacto, o contención casi
    total del cuerpo truncado dentro de 7 días."""
    if body_key:
        if group.content_key is None:
            group.content_key = content_key(group.event)
        if body_key == group.content_key:
            return True
        for member in group.members:
            if member.content_key is None:
                member.content_key = content_key(member.event)
            if member.content_key == body_key:
                return True
    if event is None:
        return False
    if _content_containment_matches(group.event, event):
        return True
    return any(
        _content_containment_matches(member.event, event)
        for member in group.members
    )


def find_group(groups: list[StoryGroup], event: NewsEvent, company: Company | None, sig: set[str]) -> StoryGroup | None:
    """Grupo cuya identidad declara la misma historia.

    La URL canónica exacta casa sin ámbito de empresa/carril (es
    identidad, no similitud); titular/firma/wire casan dentro del mismo
    emisor (o mismo carril). Si la copia casa con VARIOS grupos ya
    visibles es un puente entre ellos —la misma historia reescrita en
    dos direcciones— y se funden todos en el primero insertado,
    retirando los demás de ``groups``: absorberla solo en uno dejaba
    el otro pintado como duplicado."""
    lane = (event.metadata_ or {}).get("news_lane")
    key = (company_key(company), "macro" if lane == "macro" else "empresa")
    text_key = exact_key(original_headline(event))
    url_key = canonical_url_key(event.url)
    wire_key = _wire_burst_key(event, company)
    body_key = content_key(event)
    matches: list[StoryGroup] = []
    for group in groups:
        if group.merged:
            continue
        if url_key and _group_url_matches(group, url_key):
            matches.append(group)
            continue
        if group.key != key:
            # Fuera de ámbito: cuerpo exacto (identidad) o firma fuerte
            # cross-ticker; la similitud débil sigue sin casar empresas.
            if _group_content_matches(group, body_key, event) or _group_cross_matches(group, event=event, sig=sig, text_key=text_key):
                matches.append(group)
            continue
        if _group_matches(
            group, event=event, company=company, sig=sig,
            text_key=text_key, url_key=url_key, wire_key=wire_key,
            content_key_value=body_key,
        ):
            matches.append(group)
    if not matches:
        return None
    primary = matches[0]
    for secondary in matches[1:]:
        _merge_group_into(primary, secondary)
        groups.remove(secondary)
    return primary


def event_signature(event: NewsEvent, company: Company | None) -> set[str]:
    """Firma de comparación: tokens del titular original Y de su traducción
    española cacheada cuando existe. Medido en prod (19-oct-2026): dos copias
    de la misma nota de prensa no se agrupaban porque una ya tenía traducción
    cacheada y la otra no — firmas en idiomas disjuntos. Unir ambos idiomas
    mantiene el criterio (el solape EN↔EN o ES↔ES sigue siendo de la misma
    historia) y no junta historias distintas: dos titulares sin parentesco no
    ganan tokens compartidos por tener traducción."""
    company_tokens = _company_tokens(company.ticker if company else None, company)
    sig = signature(original_headline(event), company_tokens)
    cached = display_translation(event)
    if cached and isinstance(cached.get("text"), str) and cached["text"].strip():
        sig |= signature(cached["text"], company_tokens)
    return sig


class StoryClusterIndex:
    """Índice de grupos para el escaneo de portada: las mismas decisiones que
    ``find_group`` sobre la lista plana, pero sin recorrer todos los grupos por
    evento (medido en lab 2026-11-02: 2000 titulares distintos en un escaneo
    profundo = 1.175,7 ms, O(n²); con índice por token el mismo barrido queda
    ~lineal).

    Por qué es exacto y no aproximado:
    - ``same_story`` exige al menos 2 tokens compartidos (firmas de >= 3:
      Jaccard >= 0,50, contención >= 0,65 y 2 distintivos lo implican),
      así que el índice token -> grupos solo descarta pares que ya
      fallaban; el conteo por grupo suma la unión de representante y
      miembros, un superconjunto de cualquier firma individual.
    - El camino de titular literal (``text_key``) se conserva con un mapa
      (key, text_key) -> grupos, y la ráfaga wire con el suyo: ambos
      llegan a candidatos aunque la firma sea disjunta o corta.
    - La URL canónica exacta se indexa SIN clave (empresa, carril): es
      identidad del artículo, no parecido entre historias.
    - Se examinan TODOS los candidatos en orden de inserción, no solo el
      primero que casa: una copia puente puede casar con varios grupos
      ya visibles y hay que fundirlos (cierre transitivo), igual que en
      ``find_group``. El primario es el primero insertado que casa.
    """

    def __init__(self) -> None:
        self._groups: list[StoryGroup] = []
        # Grupo fundido -> grupo destino (cierre transitivo por puente).
        # Las entradas del índice que apuntaban al fundido se resuelven
        # al destino, así su identidad sigue localizable sin reindexar.
        self._root: dict[int, int] = {}
        self._by_token: dict[str, set[int]] = {}
        self._literal: dict[tuple, dict[str, list[int]]] = {}
        self._wire: dict[tuple, list[int]] = {}
        # URL canónica -> grupos, sin ámbito de empresa/carril (identidad).
        self._by_url: dict[str, list[int]] = {}
        # Cuerpo exacto y titular literal sin ámbito: identidad/fuerte
        # cross-ticker (el mapa _literal por clave sigue para el ámbito).
        self._by_content: dict[str, list[int]] = {}
        self._by_content_token: dict[str, set[int]] = {}
        self._literal_global: dict[str, list[int]] = {}
        self._position: dict[int, int] = {}

    @property
    def groups(self) -> list[StoryGroup]:
        """Grupos visibles, en orden de inserción: los fundidos por un
        puente ya viven en su grupo destino y no se pintan."""
        return [group for group in self._groups if not group.merged]

    @property
    def merged_count(self) -> int:
        """Grupos fundidos hasta ahora (la ruta poda sus filas al crecer)."""
        return len(self._root)

    def _resolve(self, idx: int) -> int:
        while idx in self._root:
            idx = self._root[idx]
        return idx

    def _index_identity(
        self, idx: int, group: StoryGroup, *,
        signature_tokens: set[str], text_key: str, url_key: str,
        wire_key: tuple | None, body_key: str = "",
        body_tokens: set[str] | None = None,
    ) -> None:
        for token in signature_tokens:
            self._by_token.setdefault(token, set()).add(idx)
        if text_key:
            self._literal.setdefault(group.key, {}).setdefault(text_key, []).append(idx)
            self._literal_global.setdefault(text_key, []).append(idx)
        if wire_key is not None:
            self._wire.setdefault(wire_key, []).append(idx)
        if url_key:
            self._by_url.setdefault(url_key, []).append(idx)
        if body_key:
            self._by_content.setdefault(body_key, []).append(idx)
        for token in body_tokens or ():
            self._by_content_token.setdefault(token, set()).add(idx)

    def add(self, group: StoryGroup) -> int:
        """Inserta y devuelve su posición interna (no es índice en
        ``groups``: los fundidos desaparecen de la lista visible)."""
        idx = len(self._groups)
        self._groups.append(group)
        self._position[id(group)] = idx
        url_key = group.url_key or canonical_url_key(group.event.url)
        if url_key:
            group.url_key = url_key
        if group.content_key is None:
            group.content_key = content_key(group.event)
        self._index_identity(
            idx, group, signature_tokens=group.signature,
            text_key=group.text_key, url_key=url_key,
            wire_key=_wire_burst_key(group.event, group.company),
            body_key=group.content_key or "",
            body_tokens=content_tokens(group.event),
        )
        # Miembros absorbidos antes de insertar (si los hubiera): su
        # identidad también tiene que ser localizable por el índice.
        for member in group.members:
            self._index_identity(
                idx, group, signature_tokens=member.signature,
                text_key=member.text_key, url_key=member.url_key,
                wire_key=member.wire_key,
                body_key=member.content_key or content_key(member.event),
                body_tokens=content_tokens(member.event),
            )
        return idx

    def absorb(
        self, group: StoryGroup, event: NewsEvent, sig: set[str] | None = None,
        company: Company | None = None,
    ) -> None:
        """Absorbe en el grupo Y en el índice: sin indexar la copia, una
        tercera copia idéntica a ella no llegaría ni a candidata. Si el
        grupo fue fundido por un puente, la copia entra en su destino."""
        idx = self._position.get(id(group))
        if idx is not None:
            idx = self._resolve(idx)
            group = self._groups[idx]
        absorb(group, event, sig, company)
        if idx is None:
            return
        member = group.members[-1]
        self._index_identity(
            idx, group, signature_tokens=member.signature,
            text_key=member.text_key, url_key=member.url_key,
            wire_key=member.wire_key, body_key=member.content_key or "",
            body_tokens=content_tokens(member.event),
        )

    def find(self, event: NewsEvent, company: Company | None, sig: set[str]) -> StoryGroup | None:
        lane = (event.metadata_ or {}).get("news_lane")
        key = (company_key(company), "macro" if lane == "macro" else "empresa")
        text_key = exact_key(original_headline(event))
        url_key = canonical_url_key(event.url)
        wire_key = _wire_burst_key(event, company)
        body_key = content_key(event)
        # Candidatos por firma: same_story exige >= 2 tokens compartidos
        # con UNA firma del grupo; contar contra la unión indexada del
        # grupo (representante + miembros, fundidos resueltos a su
        # destino) es un superconjunto seguro. URL, titular literal y
        # wire llegan por sus mapas aunque la firma no comparta nada.
        shared: dict[int, int] = {}
        for token in sig:
            for idx in self._by_token.get(token, ()):
                root = self._resolve(idx)
                shared[root] = shared.get(root, 0) + 1
        candidates = {idx for idx, count in shared.items() if count >= 2}
        if url_key:
            candidates.update(self._resolve(idx) for idx in self._by_url.get(url_key, ()))
        if text_key:
            candidates.update(
                self._resolve(idx)
                for idx in self._literal.get(key, {}).get(text_key, ())
            )
            # Titular literal cross-ticker: candidato global; la fuerza
            # (distintivos/ventana) la decide _group_cross_matches.
            candidates.update(
                self._resolve(idx) for idx in self._literal_global.get(text_key, ())
            )
        if body_key:
            candidates.update(self._resolve(idx) for idx in self._by_content.get(body_key, ()))
        # Cuerpo truncado: la contención >=0,90 con >=20 tokens implica
        # >=18 compartidos; contar >=12 es superconjunto seguro y llega
        # a candidata aunque el titular reescrito no comparta firma.
        body_shared: dict[int, int] = {}
        for token in content_tokens(event):
            for idx in self._by_content_token.get(token, ()):
                root = self._resolve(idx)
                body_shared[root] = body_shared.get(root, 0) + 1
        candidates.update(idx for idx, count in body_shared.items() if count >= 12)
        if wire_key is not None:
            candidates.update(self._resolve(idx) for idx in self._wire.get(wire_key, ()))
        # Todos los candidatos, no el primero que casa: la copia puede
        # ser puente entre varios grupos visibles (URL de uno, titular
        # o firma de otro) y dejar uno sin fundir lo pintaba duplicado.
        matches: list[int] = []
        for idx in sorted(candidates):
            group = self._groups[idx]
            if group.merged:
                continue
            # Identidad exacta sin ámbito: el mismo artículo atribuido
            # a otra empresa/carril no es una historia nueva.
            if url_key and _group_url_matches(group, url_key):
                matches.append(idx)
                continue
            if _group_content_matches(group, body_key, event):
                matches.append(idx)
                continue
            if group.key != key:
                if _group_cross_matches(group, event=event, sig=sig, text_key=text_key):
                    matches.append(idx)
                continue
            if _group_matches(
                group, event=event, company=company, sig=sig,
                text_key=text_key, url_key=url_key, wire_key=wire_key,
                content_key_value=body_key,
            ):
                matches.append(idx)
        if not matches:
            return None
        primary = self._groups[matches[0]]
        for secondary_idx in matches[1:]:
            _merge_group_into(primary, self._groups[secondary_idx])
            self._root[secondary_idx] = matches[0]
        return primary
