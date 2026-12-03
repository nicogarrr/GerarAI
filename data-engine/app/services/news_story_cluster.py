"""Agrupación de la misma historia entre medios (portada de /api/news).

Una misma noticia llega por varios agregadores (Yahoo, Moomoo,
MarketScreener...) con titulares reescritos y a veces en distinto idioma. La
deduplicación literal (mismo titular normalizado) no los detecta y la portada
repetía la misma historia dos o tres veces.

Criterio determinista, sin LLM: solo se agrupan eventos de la MISMA empresa
(o ambos del carril macro) publicados dentro de una ventana de 48 h cuya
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
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.models import Company, NewsEvent
from app.services.news_headline_translation import display_translation, original_headline

WINDOW = timedelta(hours=48)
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
}

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _normalize(text: str) -> str:
    folded = unicodedata.normalize("NFD", text.casefold())
    stripped = "".join(ch for ch in folded if unicodedata.category(ch) != "Mn")
    return stripped


def _company_tokens(ticker: str | None, company: Company | None) -> set[str]:
    tokens: set[str] = set()
    if ticker:
        tokens.add(_normalize(ticker))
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
    """Tokens de contenido del titular: sin stopwords ni tokens de la empresa."""
    return {
        token
        for token in _TOKEN_RE.findall(_normalize(text))
        if token not in _STOPWORDS and token not in company_tokens and len(token) > 1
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
    return " ".join(_TOKEN_RE.findall(_normalize(text)))


@dataclass
class StoryGroup:
    """Una historia en portada: evento representante + cobertura absorbida."""

    event: NewsEvent
    company: Company | None
    signature: set[str]
    text_key: str
    coverage: list[dict] = field(default_factory=list)

    @property
    def key(self) -> tuple:
        lane = (self.event.metadata_ or {}).get("news_lane")
        return (self.company.id if self.company else None, "macro" if lane == "macro" else "empresa")


def absorb(group: StoryGroup, event: NewsEvent) -> None:
    """Añade un evento absorbido a la cobertura del grupo (fuente + URL visibles)."""
    group.coverage.append({"source": event.source, "url": event.url, "title": original_headline(event)})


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
    return (company.id, collapsed, event.date.replace(second=0, microsecond=0))


def find_group(groups: list[StoryGroup], event: NewsEvent, company: Company | None, sig: set[str]) -> StoryGroup | None:
    """Grupo del mismo emisor (o mismo carril) cuya firma declara la misma historia."""
    lane = (event.metadata_ or {}).get("news_lane")
    key = (company.id if company else None, "macro" if lane == "macro" else "empresa")
    text_key = exact_key(original_headline(event))
    wire_key = _wire_burst_key(event, company)
    for group in groups:
        if group.key != key:
            continue
        if text_key and group.text_key == text_key and abs(group.event.date - event.date) <= WINDOW:
            return group
        if same_story(group.signature, sig, group.event.date, event.date):
            return group
        if wire_key is not None and _wire_burst_key(group.event, group.company) == wire_key:
            return group
    return None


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
    - ``same_story`` devuelve siempre False cuando las firmas no comparten
      ningún token (las tres salidas True exigen intersección no vacía), así
      que el índice token -> grupos solo descarta pares que ya fallaban.
    - El camino de titular literal (``text_key``) se conserva con un mapa
      (key, text_key) -> grupos; gana el primer grupo dentro de ventana igual
      que en el recorrido lineal.
    - Los candidatos se examinan en orden de inserción: el primer grupo que
      casa es el mismo que devolvía ``find_group``.
    """

    def __init__(self) -> None:
        self.groups: list[StoryGroup] = []
        self._by_token: dict[str, set[int]] = {}
        self._literal: dict[tuple, dict[str, list[int]]] = {}
        self._wire: dict[tuple, list[int]] = {}

    def add(self, group: StoryGroup) -> int:
        """Inserta y devuelve la posición del grupo (la usa ``("story", i)``)."""
        idx = len(self.groups)
        self.groups.append(group)
        for token in group.signature:
            self._by_token.setdefault(token, set()).add(idx)
        if group.text_key:
            self._literal.setdefault(group.key, {}).setdefault(group.text_key, []).append(idx)
        wire_key = _wire_burst_key(group.event, group.company)
        if wire_key is not None:
            self._wire.setdefault(wire_key, []).append(idx)
        return idx

    def find(self, event: NewsEvent, company: Company | None, sig: set[str]) -> StoryGroup | None:
        lane = (event.metadata_ or {}).get("news_lane")
        key = (company.id if company else None, "macro" if lane == "macro" else "empresa")
        text_key = exact_key(original_headline(event))
        wire_key = _wire_burst_key(event, company)
        candidates: set[int] = set()
        for token in sig:
            candidates.update(self._by_token.get(token, ()))
        if text_key:
            candidates.update(self._literal.get(key, {}).get(text_key, ()))
        if wire_key is not None:
            candidates.update(self._wire.get(wire_key, ()))
        for idx in sorted(candidates):
            group = self.groups[idx]
            if group.key != key:
                continue
            if text_key and group.text_key == text_key and abs(group.event.date - event.date) <= WINDOW:
                return group
            if same_story(group.signature, sig, group.event.date, event.date):
                return group
            if wire_key is not None and _wire_burst_key(group.event, group.company) == wire_key:
                return group
        return None
