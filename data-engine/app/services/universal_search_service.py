"""Tenant-safe hybrid search across the complete investment research corpus."""

from __future__ import annotations

import logging
import math
import os
import re
import threading
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Float,
    Integer,
    String,
    case,
    cast,
    column,
    exists,
    false,
    func,
    literal_column,
    or_,
    select,
    text,
    values,
)
from sqlalchemy.dialects.postgresql import JSONB, TSQUERY
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import (
    CalculatedMetric,
    Claim,
    Company,
    DecisionJournalEntry,
    DecisionLesson,
    Document,
    DocumentChunk,
    FinancialFact,
    InvestmentCaseStudy,
    InvestmentPrinciple,
    KnowledgeChunk,
    KnowledgeCollection,
    KnowledgeDocument,
    ThesisSection,
)
from app.services.source_hierarchy_service import SOURCE_TIERS, classify_source

TOKEN_RE = re.compile(r"[\w.-]+", re.UNICODE)

# La pata vectorial es un enriquecimiento del FTS, no su puerta: los
# candidatos lexicos ya estan calculados cuando se pide el vector, pero
# la respuesta entera esperaba a embeber la consulta (puerta de
# inferencia compartida con ingest/backfill, hasta 3 s de espera) y a
# Qdrant (cliente sin timeout). Con la cola de indexado saturando la
# CPU, eso agotaba el presupuesto del cliente y Biblioteca ensenaba
# «sin fragmentos» teniendo el FTS listo. Deadline propio: pasado el
# plazo se devuelve el lexico con vector_status unavailable:TimeoutError.
# El hilo abandonado sigue hasta terminar (embeber/Qdrant no se
# cancelan), asi que el numero de patas vectoriales en vuelo se acota
# con un semaforo: sin hueco, esta busqueda degrada a lexico ya.
VECTOR_SEARCH_TIMEOUT_SECONDS = 2.5
# El carril de identidad (autor/titulo/ticker/URL...) no tiene indice: es
# un barrido por fragmento con la identidad del documento repetida en
# cada fila. Iba en la MISMA sentencia SQL que el carril de cuerpo
# (UNION + GROUP BY), asi que su barrido bajo saturacion retenia tambien
# los aciertos GIN ya resueltos y la respuesta entera vencia en cliente.
# Ahora cada carril se ejecuta por separado y el de identidad tiene
# deadline propio: si vence, se sirven los fragmentos del cuerpo con
# identity_status=unavailable:TimeoutError en retrieval, igual que la
# pata vectorial degrada a lexico sin fingir un cero.
IDENTITY_LANE_TIMEOUT_MS = 4_000
logger = logging.getLogger(__name__)
_VECTOR_GATE = threading.BoundedSemaphore(2)


def _search_vector_bounded(search_fn, *args, **kwargs):
    """Ejecuta la busqueda vectorial con deadline; None si no hay hueco.

    Lanza FutureTimeoutError si agota el plazo y propaga cualquier
    error del propio buscador, para que el llamador marque el estado
    real en vector_status en vez de fingir «sin evidencia».
    """
    if not _VECTOR_GATE.acquire(blocking=False):
        return None

    def _run():
        try:
            return search_fn(*args, **kwargs)
        finally:
            _VECTOR_GATE.release()
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="vector-search")
    try:
        return executor.submit(_run).result(timeout=VECTOR_SEARCH_TIMEOUT_SECONDS)
    finally:
        # Sin esperar al hilo abandonado: su semaforo se libera al acabar.
        executor.shutdown(wait=False)


def json_list_contains(column: Any, value: int, dialect_name: str | None) -> Any:
    """``value`` está en la lista JSON ``column``.

    ``JSON.contains`` genera un LIKE: en Postgres rompe («operator does not exist:
    json ~~ text», 500) y en SQLite solo casaba listas de un único elemento.
    """
    if dialect_name == "postgresql":
        return cast(column, JSONB).contains([value])
    items = func.json_each(column).table_valued("value")
    return exists(select(items.c.value).where(items.c.value == value))
RRF_K = 60


def _rows(db: Session, statement: Any) -> list[tuple[Any, ...]]:
    """Filas como tuplas planas: SQLAlchemy 2.1 tipa Row por columna y pyright
    no puede desempaquetar la salida de ``_fts`` (sin anotar)."""
    return [tuple(row) for row in db.execute(statement).all()]


@dataclass
class SearchCandidate:
    key: str
    entity_type: str
    entity_id: int
    title: str
    text: str
    company_id: int | None = None
    ticker: str | None = None
    source_type: str | None = None
    source_url: str | None = None
    collection_id: int | None = None
    collection: str | None = None
    status: str | None = None
    as_of: date | datetime | None = None
    metadata: dict[str, Any] | None = None
    identity_terms: tuple[str | None, ...] = ()


def _tokens(value: str) -> list[str]:
    return [token.lower() for token in TOKEN_RE.findall(value) if len(token) > 1]


# Sopa de etiquetas XBRL/XML: conceptos con namespace («us-gaap:Revenues»),
# atributos de contexto («contextRef=», «unitRef=») y etiquetas. Un fragmento
# así repite los términos de la consulta como nombres de concepto y copaba
# la Biblioteca por frecuencia, por delante del texto narrativo del mismo
# filing; además el mismo bloque se reingiere en varios documentos.
_MACHINE_MARKUP_RE = re.compile(
    r"(?:[a-z][\w-]*:[A-Z][\w]*|</?[a-z][\w:-]*\s|contextRef|unitRef|"
    r"decimals=|xbrli:|iso4217:)",
)


def _token_hits(token: str, text: str) -> int:
    """Ocurrencias como palabra (plural tolerado), no como subcadena.

    La subcadena hacía casar «bn» dentro de «abnormal» y «revenue» dentro
    del concepto CamelCase «RevenueFromContractWithCustomer»: relevancia
    falsa. El guión bajo y los dos puntos sí separan («return_on_invested_
    capital», «us-gaap:Revenues» casa «revenue» por el plural).
    """
    stem = token[:-1] if len(token) > 3 and token.endswith("s") else token
    pattern = rf"(?<![a-z0-9]){re.escape(stem)}(?:e?s)?(?![a-z0-9])"
    return len(re.findall(pattern, text))


def _lexical_score(query: str, candidate: SearchCandidate) -> float:
    query_tokens = _tokens(query)
    if not query_tokens:
        return 0.0
    metadata = candidate.metadata or {}
    identity = " ".join(
        str(metadata.get(key) or "")
        for key in ("author", "document_type", "filename")
    )
    identity = " ".join(filter(None, (identity, candidate.collection, *candidate.identity_terms)))
    text = f"{candidate.title} {identity} {candidate.text}".lower()
    title = candidate.title.lower()
    hits = {token: _token_hits(token, text) for token in set(query_tokens)}
    matched = sum(1 for count in hits.values() if count)
    # El ticker del candidato es identidad, no texto: buscar «ASTS» debe
    # puntuar el documento DE ASTS aunque el fragmento hable de la empresa
    # por su nombre y nunca repita el símbolo (y al revés: el filing ajeno
    # que lo cita una vez entre comparables no es «de» ASTS).
    ticker = (candidate.ticker or "").lower()
    ticker_hit = bool(ticker) and ticker in hits
    if not matched and not ticker_hit:
        return 0.0
    if ticker_hit and not hits[ticker]:
        matched += 1
    coverage = matched / len(set(query_tokens))
    frequency = sum(min(count, 5) for count in hits.values())
    title_hits = sum(1 for token in set(query_tokens) if _token_hits(token, title))
    phrase = 1.0 if query.strip().lower() in text else 0.0
    score = coverage * 4 + math.log1p(frequency) + title_hits * 0.4 + phrase * 2
    if ticker_hit:
        # Identidad por encima de la frase citada de pasada en otro texto.
        score += 3.0
    # Penaliza la densidad de marcado, no la presencia: un filing iXBRL
    # con narrativa y algún concepto suelto apenas se mueve; un bloque
    # de hechos XBRL puros baja por debajo del texto que lo explica.
    # Sigue apareciendo si es la única evidencia (factor mínimo 0,25).
    words = max(len(text.split()), 1)
    markup_density = len(_MACHINE_MARKUP_RE.findall(candidate.text)) / words
    if markup_density > 0.02:
        score *= max(0.25, 1.0 - markup_density * 4)
    return score


def _source_tier(item: SearchCandidate):
    """Nivel de fuente honesto para el corpus de Biblioteca.

    ``source_type`` de un fragmento de Biblioteca es el tipo de documento
    (``book``, ``fund_letter``…), no su procedencia: clasificarlo tal cual
    caía en «fuente desconocida» aunque el documento tiene título, autor,
    colección y a veces URL. Si la URL es de un regulador o un medio
    conocido manda esa procedencia; si no, es material del corpus del
    usuario (nivel de entrada del usuario), nunca una fuente oficial
    inventada ni una desconocida falsa.
    """
    if item.entity_type in {"knowledge_chunk", "investment_principle"}:
        by_url = classify_source(None, item.source_url)
        if by_url.key != "tier_unknown":
            return by_url
        return SOURCE_TIERS["tier_7_user_input"]
    return classify_source(item.source_type, item.source_url)


def _parent_document_key(item: SearchCandidate) -> str | None:
    if item.entity_type not in {"document_chunk", "knowledge_chunk"}:
        return None
    metadata = item.metadata or {}
    parent = metadata.get("document_id") or metadata.get("knowledge_document_id")
    return f"{item.entity_type}:{parent}" if parent else None


def _shingles(text: str) -> frozenset[tuple[str, ...]]:
    """Shingles de 5 palabras sin cifras puras.

    Las cifras se retiran porque la copia reingerida del mismo bloque
    (instancia XBRL actualizada, filing con otra fecha/página) difiere
    justo en los números: con ellos el duplicado parecía texto nuevo.
    """
    words = [
        word for word in re.sub(r"\W+", " ", text.lower()).split()
        if not word.isdigit()
    ]
    if len(words) < 12:
        return frozenset()
    return frozenset(tuple(words[i:i + 5]) for i in range(len(words) - 4))


def _near_duplicate(
    shingles: frozenset[tuple[str, ...]],
    kept: list[frozenset[tuple[str, ...]]],
) -> bool:
    """Casi-duplicado de un fragmento ya conservado (re-test 304d5179).

    El duplicado exacto ya se retiraba, pero la misma evidencia con
    cabecera/pie de página, truncada o con las cifras actualizadas
    salía dos y tres veces en la primera página. Contención >=0,8
    (copia truncada dentro de la completa) o Jaccard >=0,75 es la
    misma evidencia para el lector; fragmentos cortos (<12 palabras,
    sin shingles) solo se deduplican exactos para no borrar claims
    breves parecidos pero distintos.
    """
    if not shingles:
        return False
    for other in kept:
        if not other:
            continue
        # Filtro de tamaño: sin solape posible no se intersecta.
        if min(len(shingles), len(other)) < 0.6 * max(len(shingles), len(other)):
            continue
        overlap = len(shingles & other)
        if not overlap:
            continue
        if overlap / min(len(shingles), len(other)) >= 0.8:
            return True
        if overlap / len(shingles | other) >= 0.75:
            return True
    return False


_FISCAL_YEAR_RE = re.compile(
    r"\b(?:fy|fiscal\s+year|ejercicio\s+fiscal)\s*[-:]?\s*((?:19|20)\d{2})\b",
    re.IGNORECASE,
)


def _explicit_fiscal_years(item: SearchCandidate) -> tuple[str, ...]:
    if item.entity_type not in {"document_chunk", "knowledge_chunk"}:
        return ()
    return tuple(sorted(set(_FISCAL_YEAR_RE.findall(f"{item.title}\n{item.text}"))))


def _diversify_ranked(
    ranked: list[tuple[float, SearchCandidate]],
    tier_of: Callable[[SearchCandidate], int] | None = None,
) -> list[tuple[float, SearchCandidate]]:
    """Sin duplicados exactos ni casi-duplicados, sin copar la página.

    El mismo fragmento reingerido (instancia XBRL + filing, o dos copias
    del documento) salía repetido fila a fila: se conserva la mejor copia,
    también cuando la copia trae cabecera/pie, viene truncada o solo
    cambian las cifras. Del mismo documento se conservan todos los
    fragmentos (el total y la paginación siguen siendo honestos), pero a
    partir del tercero —la vista previa agrupada— cada fragmento extra se
    penaliza para que la primera página mezcle documentos en vez de ser
    un solo filing.
    """
    seen_texts: set[tuple[tuple[str, ...], str]] = set()
    kept_shingles: dict[tuple[str, ...], list[frozenset[tuple[str, ...]]]] = {}
    unique: list[tuple[float, SearchCandidate]] = []
    for score, item in ranked:
        # No se debe colapsar evidencia de periodos fiscales distintos.
        # Una fecha sin etiqueta fiscal no aporta identidad al periodo.
        years = _explicit_fiscal_years(item)
        fingerprint = re.sub(r"\W+", " ", item.text.lower()).strip()
        if fingerprint and (years, fingerprint) in seen_texts:
            continue
        shingles = _shingles(item.text)
        if _near_duplicate(shingles, kept_shingles.get(years, [])):
            continue
        if fingerprint:
            seen_texts.add((years, fingerprint))
        if shingles:
            kept_shingles.setdefault(years, []).append(shingles)
        unique.append((score, item))
    occurrences: dict[str, int] = {}
    adjusted: list[tuple[float, SearchCandidate]] = []
    for score, item in unique:
        parent = _parent_document_key(item)
        occurrence = occurrences.get(parent, 0) if parent else 0
        if parent:
            occurrences[parent] = occurrence + 1
        # Penalización proporcional a la puntuación (invariante de escala):
        # el cuarto fragmento de un documento pierde un 20 % y baja tras
        # los primeros de otros documentos sin desaparecer del total.
        penalty = score * 0.2 * (occurrence - 2) if occurrence >= 3 and score > 0 else 0.0
        adjusted.append((score - penalty, item))
    order = {id(item): index for index, (_, item) in enumerate(unique)}
    # El nivel (entidad > léxico > solo semántico) manda sobre la
    # puntuación ajustada: diversificar no puede devolver el ruido
    # vectorial por delante de la coincidencia exacta.
    adjusted.sort(
        key=lambda pair: (
            tier_of(pair[1]) if tier_of is not None else 0,
            pair[0],
            -order[id(pair[1])],
        ),
        reverse=True,
    )
    return adjusted


class UniversalSearchService:
    """PostgreSQL FTS + optional Qdrant + RRF + deterministic reranking."""

    def search(
        self,
        db: Session,
        query: str,
        *,
        ticker: str | None = None,
        entity_types: set[str] | None = None,
        source_types: set[str] | None = None,
        document_types: set[str] | None = None,
        document_language: str | None = None,
        collection_id: int | None = None,
        statuses: set[str] | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        limit: int = 20,
        offset: int = 0,
        include_vector: bool = True,
    ) -> dict[str, Any]:
        tenant_id = db.info.get("tenant_id")
        if tenant_id is None:
            raise ValueError("Tenant context is required for universal search")
        query = query.strip()
        if not query:
            raise ValueError("Search query cannot be empty")
        self._identity_lane_degraded = False
        company = None
        if ticker:
            company = db.scalar(select(Company).where(Company.ticker == ticker.strip().upper()))
            if company is None:
                return self._not_found(
                    query,
                    include_vector,
                    ticker=ticker.strip().upper(),
                    entity_types=entity_types,
                    source_types=source_types,
                    document_types=document_types,
                    document_language=document_language,
                    collection_id=collection_id,
                    statuses=statuses,
                    date_from=date_from,
                    date_to=date_to,
                )

        # Cuando hay filtros de Biblioteca, solo una fila con documento
        # de Biblioteca (fragmento o principio) puede satisfacerlos.
        knowledge_document_filters = []
        if document_types:
            knowledge_document_filters.append(KnowledgeDocument.document_type.in_(document_types))
        if document_language:
            knowledge_document_filters.append(func.lower(KnowledgeDocument.language) == document_language)

        candidates = self._candidates(
            db,
            query,
            company=company,
            entity_types=entity_types,
            collection_id=collection_id,
            knowledge_document_filters=knowledge_document_filters,
        )
        # `company.ticker` viaja hasta el corpus de Biblioteca: el filtro de
        # ticker también limita cartas/libros (KnowledgeDocument.ticker).
        candidates = [
            item
            for item in candidates
            if self._matches_filters(
                item,
                source_types=source_types,
                statuses=statuses,
                date_from=date_from,
                date_to=date_to,
            )
        ]
        lexical = sorted(
            ((item, _lexical_score(query, item)) for item in candidates),
            key=lambda pair: pair[1],
            reverse=True,
        )
        lexical = [pair for pair in lexical if pair[1] > 0]

        vector_rows: list[dict[str, Any]] = []
        vector_status = "disabled"
        if include_vector and os.getenv("CAVAAI_ENABLE_VECTOR_SEARCH") == "1":
            vector_status = "available"
            try:
                from app.services.rag import RAGIndex

                # Fail-closed (auditoría 3, P1 nº 7): el default de
                # RAGIndex.search es fail-open (devuelve [] con warning),
                # así que sin raise_on_error el except de abajo era código
                # muerto y una caída de Qdrant dejaba vector_status en
                # "available" con cero filas: indistinguible de "sin
                # evidencia". Con raise_on_error=True la caída llega aquí
                # y se marca unavailable:<tipo> con modo lexical_only.
                vector_filters: dict[str, Any] = {}
                if knowledge_document_filters:
                    # Los puntos existentes ya traen knowledge_document_id.
                    # Usar la selección canónica SQL permite filtrar denso y
                    # sparse antes del top-K sin reindexar por idioma.
                    allowed = select(KnowledgeDocument.id).where(
                        KnowledgeDocument.tenant_id == tenant_id, *knowledge_document_filters,
                    )
                    if collection_id is not None:
                        allowed = allowed.where(KnowledgeDocument.collection_id == collection_id)
                    matched_ids = list(db.scalars(allowed))
                    vector_filters = {"entity_type": "knowledge_chunk", "knowledge_document_ids": matched_ids}
                if not knowledge_document_filters or vector_filters["knowledge_document_ids"]:
                    bounded = _search_vector_bounded(
                        RAGIndex().search,
                        query,
                        ticker=company.ticker if company else None,
                        limit=max(limit * 3, 30),
                        tenant_id=tenant_id,
                        raise_on_error=True,
                        **vector_filters,
                    )
                    if bounded is None:
                        # Patas vectoriales en vuelo al tope: degradar a
                        # lexico ya en vez de encolar otra detras de la
                        # saturacion que se quiere esquivar.
                        vector_status = "unavailable:Busy"
                        vector_rows = []
                    else:
                        vector_rows = bounded
            except FutureTimeoutError:
                vector_status = "unavailable:TimeoutError"
                vector_rows = []
            except Exception as exc:  # pragma: no cover - external boundary
                vector_status = f"unavailable:{type(exc).__name__}"
                vector_rows = []

        # PostgreSQL FTS deliberately returns only lexical matches.  Hydrate
        # vector-only hits so semantic retrieval can contribute independent
        # candidates to RRF instead of merely reordering lexical matches.
        known_keys = {item.key for item in candidates}
        for item in self._hydrate_vector_candidates(
            db,
            vector_rows,
            company=company,
            entity_types=entity_types,
            collection_id=collection_id,
            knowledge_document_filters=knowledge_document_filters,
        ):
            if item.key in known_keys:
                continue
            if not self._matches_filters(
                item,
                source_types=source_types,
                statuses=statuses,
                date_from=date_from,
                date_to=date_to,
            ):
                continue
            candidates.append(item)
            known_keys.add(item.key)

        # Referencia completa: claim/tesis/lección conocen su empresa por
        # company_id pero llegaban sin ticker, así que la ficha no podía
        # mostrar la insignia ni el enlace «Ver la ficha de X». Una sola
        # consulta resuelve los tickers que falten.
        missing_company_ids = {
            item.company_id
            for item in candidates
            if item.company_id is not None and item.ticker is None
        }
        if missing_company_ids:
            ticker_by_id = dict(
                db.execute(
                    select(Company.id, Company.ticker).where(Company.id.in_(missing_company_ids))
                ).all()
            )
            for item in candidates:
                if item.ticker is None and item.company_id is not None:
                    item.ticker = ticker_by_id.get(item.company_id)

        by_key = {item.key: item for item in candidates}
        rrf: dict[str, float] = {}
        lexical_scores: dict[str, float] = {}
        vector_scores: dict[str, float] = {}
        for rank, (item, score) in enumerate(lexical, start=1):
            rrf[item.key] = rrf.get(item.key, 0.0) + 1 / (RRF_K + rank)
            lexical_scores[item.key] = score
        for rank, row in enumerate(vector_rows, start=1):
            key = self._vector_key(row)
            if key not in by_key:
                continue
            rrf[key] = rrf.get(key, 0.0) + 1 / (RRF_K + rank)
            vector_scores[key] = float(row.get("score") or 0)

        max_lexical = max(lexical_scores.values(), default=0.0)
        ranked: list[tuple[float, SearchCandidate]] = []
        for key, fusion_score in rrf.items():
            item = by_key[key]
            source = _source_tier(item)
            # Bonos en la escala del RRF (primero ~0,016, décimo ~0,013,
            # centésimo ~0,006), no por encima de él: con 0,12/0,08 la
            # jerarquía de fuente y el estado mandaban sobre la relevancia
            # y un filing oficial que citaba el ticker de pasada encabezaba
            # la búsqueda por delante del documento que trata de él. Ahora
            # desempatan entre relevancias parecidas (la fuente oficial
            # gana a igualdad práctica) sin enterrar el mejor resultado.
            # El RRF además comprime la magnitud: rango 1 y 2 casi empatan
            # aunque uno trate del tema y el otro lo cite una vez, así que
            # la magnitud léxica normalizada aporta su propio término.
            canonical_bonus = 0.001 if item.status in {"approved", "verified", "active"} else 0
            hierarchy_bonus = (source.trust_score / max(source.rank, 1)) * 0.002
            lexical_magnitude = (
                0.008 * lexical_scores.get(item.key, 0) / max_lexical
                if max_lexical > 0 else 0.0
            )
            ranked.append((
                fusion_score + hierarchy_bonus + canonical_bonus + lexical_magnitude,
                item,
            ))
        # Nivel de entidad antes que la fusión: buscar un ticker es
        # buscar ESA empresa. Sin nivel, un fragmento solo semántico
        # (sin el término en ningún campo) podía ocupar hueco de la
        # primera página —la Biblioteca pide 12— y empujar fuera al
        # documento de la empresa; y una mención de pasada competía
        # en RRF con el documento cuyo ticker es la consulta. El
        # semántico no se descarta: va tras todo lo léxico y la UI lo
        # pliega como «solo relacionado por tema».
        query_tokens = set(_tokens(query))

        def _entity_tier(item: SearchCandidate) -> int:
            ticker = (item.ticker or "").lower()
            if ticker and len(query_tokens) == 1 and ticker in query_tokens:
                return 2
            return 1 if lexical_scores.get(item.key, 0) > 0 else 0

        ranked.sort(
            key=lambda pair: (
                _entity_tier(pair[1]),
                pair[0],
                lexical_scores.get(pair[1].key, 0),
            ),
            reverse=True,
        )
        ranked = _diversify_ranked(ranked, tier_of=_entity_tier)

        # `total` cuenta todo lo clasificado y `offset` salta las páginas ya
        # vistas: antes la página 2 devolvía otra vez la 1 y el total era el
        # tamaño de la página, así que nunca había «siguiente».
        start = max(0, offset)
        page_rows = ranked[start : start + max(1, min(limit, 100))]
        results = []
        for rerank_score, item in page_rows:
            tier = _source_tier(item)
            metadata = item.metadata or {}
            results.append(
                {
                    "entity_type": item.entity_type,
                    "entity_id": item.entity_id,
                    "title": item.title,
                    "text": item.text,
                    "ticker": item.ticker,
                    "company_id": item.company_id,
                    "collection_id": item.collection_id,
                    "collection": item.collection,
                    "status": item.status,
                    "source_type": item.source_type,
                    "source_url": item.source_url,
                    # Procedencia visible sin adivinar: autor del documento
                    # de Biblioteca y si el fragmento ya está en el índice
                    # semántico que responde preguntas (None = no aplica o
                    # no consta; nunca un falso «buscable»).
                    "author": metadata.get("author"),
                    "semantic_indexed": metadata.get("semantic_indexed"),
                    "source_tier": tier.key,
                    "source_trust": tier.trust_score,
                    "as_of": item.as_of,
                    "metadata": item.metadata or {},
                    "scores": {
                        "lexical": round(lexical_scores.get(item.key, 0), 8),
                        "vector": round(vector_scores.get(item.key, 0), 8),
                        "rrf": round(rrf[item.key], 8),
                        "reranker": round(rerank_score, 8),
                    },
                    "citation": f"{item.entity_type}:{item.entity_id}",
                }
            )
        return {
            "query": query,
            "filters": {
                "ticker": company.ticker if company else None,
                "entity_types": sorted(entity_types) if entity_types else [],
                "source_types": sorted(source_types) if source_types else [],
                "document_types": sorted(document_types) if document_types else [],
                "document_language": document_language,
                "collection_id": collection_id,
                "statuses": sorted(statuses) if statuses else [],
                "date_from": date_from,
                "date_to": date_to,
            },
            "retrieval": {
                # Modo real: hybrid solo si el vector aportó candidatos al
                # RRF; en cualquier otro caso lexical_only honesto.
                "mode": "hybrid" if vector_scores else "lexical_only",
                "lexical_backend": (
                    "postgresql_full_text"
                    if db.bind and db.bind.dialect.name == "postgresql"
                    else "portable_lexical_fallback"
                ),
                "vector_backend": "qdrant",
                "vector_status": vector_status,
                **({"identity_status": "unavailable:TimeoutError"}
                   if getattr(self, "_identity_lane_degraded", False) else {}),
                "fusion": "reciprocal_rank_fusion",
                "rrf_k": RRF_K,
                "reranker": "financial_source_hierarchy_v1",
            },
            "total": len(ranked),
            "results": results,
        }

    @staticmethod
    def _not_found(
        query: str,
        include_vector: bool,
        *,
        ticker: str | None = None,
        entity_types: set[str] | None = None,
        source_types: set[str] | None = None,
        document_types: set[str] | None = None,
        document_language: str | None = None,
        collection_id: int | None = None,
        statuses: set[str] | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
    ) -> dict[str, Any]:
        # El cero por ticker inexistente lleva el mismo eco de filtros que
        # una búsqueda normal: el frontend confirma los filtros contra ese
        # eco y sin él no puede explicar (ni distinguir) la ausencia.
        return {
            "query": query,
            "status": "not_found",
            "filters": {
                "ticker": ticker,
                "entity_types": sorted(entity_types) if entity_types else [],
                "source_types": sorted(source_types) if source_types else [],
                "document_types": sorted(document_types) if document_types else [],
                "document_language": document_language,
                "collection_id": collection_id,
                "statuses": sorted(statuses) if statuses else [],
                "date_from": date_from,
                "date_to": date_to,
            },
            "retrieval": {"mode": "lexical_only", "vector_requested": include_vector},
            "total": 0,
            "results": [],
        }

    @staticmethod
    def _vector_key(row: dict[str, Any]) -> str:
        entity_type = row.get("entity_type")
        entity_id = row.get("entity_id")
        if entity_type and entity_id is not None:
            return f"{entity_type}:{entity_id}"
        return ""

    @staticmethod
    def _matches_filters(
        item: SearchCandidate,
        *,
        source_types: set[str] | None,
        statuses: set[str] | None,
        date_from: date | None,
        date_to: date | None,
    ) -> bool:
        if source_types and item.source_type not in source_types:
            return False
        if statuses and item.status not in statuses:
            return False
        item_date = item.as_of.date() if isinstance(item.as_of, datetime) else item.as_of
        if date_from and (item_date is None or item_date < date_from):
            return False
        if date_to and (item_date is None or item_date > date_to):
            return False
        return True

    @staticmethod
    def _fts(statement, column, query: str, db: Session, *, order_by=None):
        return UniversalSearchService._fts_columns(
            statement, [column], query, db, order_by=order_by
        )

    @staticmethod
    def _fts_columns(statement, columns, query: str, db: Session, *, order_by=None):
        """Candidatos FTS sobre TODAS las columnas de identidad, ordenados.

        Antes el FTS de Biblioteca solo miraba el texto del fragmento:
        buscar por autor, título, ticker o metadatos (nombre de fichero,
        colección, tipo) no devolvía nada en PostgreSQL aunque el
        documento existiera —los tests SQLite no lo veían porque allí
        ``_fts`` no filtraba y el ``limit(300)`` sin orden cogía un
        subconjunto arbitrario—. Ahora la condición cubre todas las
        columnas, el límite se aplica DESPUÉS de ordenar por rango FTS
        (PostgreSQL) y fuera de PostgreSQL se filtra por término con
        ILIKE para que el comportamiento sea el mismo que se testea.
        """
        if db.bind and db.bind.dialect.name == "postgresql":
            tsquery = func.websearch_to_tsquery("simple", query)
            vector = func.to_tsvector(
                "simple",
                func.concat_ws(
                    " ", *[func.coalesce(cast(column, String), "") for column in columns]
                ),
            )
            statement = statement.where(vector.op("@@")(tsquery))
            statement = statement.order_by(func.ts_rank(vector, tsquery).desc())
        else:
            tokens = _tokens(query)
            if tokens:
                statement = statement.where(or_(*(
                    cast(column, String).ilike(f"%{token}%")
                    for token in tokens
                    for column in columns
                )))
        if order_by is not None:
            statement = statement.order_by(order_by)
        return statement

    @staticmethod
    def _fts_url_identity(column, db: Session):
        # PostgreSQL puede tokenizar la URL entera y su ruta como lexemas
        # indivisibles. Añade los segmentos sin perder URL/host completos.
        if db.bind and db.bind.dialect.name == "postgresql":
            return [column, func.regexp_replace(column, r"[:/?#&=]+", " ", "g")]
        return [column]

    @staticmethod
    def _lane_rows_with_deadline(db: Session, lane_statement, timeout_ms: int):
        """Filas del carril con statement_timeout local; ([], True) si vence.

        El deadline vive en un savepoint: si Postgres cancela la consulta
        (57014) solo se deshace ese savepoint y la sesion sigue usable
        para recuperar los textos del carril de cuerpo. Cualquier otro
        error propaga: degradar un fallo real a «sin identidad» seria
        fingir un cero.
        """
        previous = db.execute(text("SHOW statement_timeout")).scalar()
        try:
            with db.begin_nested():
                db.execute(
                    text("SELECT set_config('statement_timeout', :value, true)"),
                    {"value": f"{int(timeout_ms)}ms"},
                )
                rows = [tuple(row) for row in db.execute(lane_statement).all()]
                db.execute(
                    text("SELECT set_config('statement_timeout', :value, true)"),
                    {"value": str(previous)},
                )
            return rows, False
        except DBAPIError as exc:
            code = getattr(exc.orig, "pgcode", None) or getattr(exc.orig, "sqlstate", None)
            if code != "57014":
                raise
            return [], True

    def _indexed_fts_with_identity(self, statement, body, identity, query: str, db: Session, *, row_id):
        """Candidatos en carriles separados para conservar el GIN del fragmento.

        El índice de 0012 solo cubre la expresión exacta de `body`, no una
        concatenación cruzando tablas. El carril de identidad primero hace
        match sobre campos cortos y solo ahí verifica las búsquedas mixtas.
        Cada carril ordena y limita sus IDs antes de recuperar los textos,
        y se EJECUTA por separado: en una sola sentencia (UNION + GROUP
        BY) el barrido sin indice del carril de identidad retenia tambien
        los aciertos GIN del cuerpo hasta vencer el presupuesto del
        cliente. El de identidad lleva deadline propio y degrada a
        solo-cuerpo (identity_status en retrieval) si vence.
        """
        cap = 300
        if not db.bind or db.bind.dialect.name != "postgresql":
            return UniversalSearchService._fts_columns(
                statement, [body, *identity], query, db, order_by=row_id,
            ).limit(cap)
        simple = literal_column("'simple'")
        empty = literal_column("''")
        tsquery = func.websearch_to_tsquery(simple, query)
        body_vector = func.to_tsvector(simple, func.coalesce(body, empty))
        identity_vector = func.to_tsvector(
            simple, func.concat_ws(" ", *[func.coalesce(cast(col, String), empty) for col in identity]),
        )
        body_match = body_vector.bool_op("@@")(tsquery)
        identity_match = identity_vector.bool_op("@@")(tsquery)
        mixed_match = body_vector.op("||")(identity_vector).bool_op("@@")(tsquery)
        tokens = sorted(set(_tokens(query)))
        any_identity = or_(*(identity_vector.bool_op("@@")(func.plainto_tsquery(simple, token)) for token in tokens)) if tokens else false()
        # websearch_to_tsquery interpreta el guion como negación cuando va
        # delante de una palabra o frase. Si hay guiones, no se deja que
        # un carril haga entrar una coincidencia que el otro campo excluye.
        # querytree conserva el componente que el GIN puede preseleccionar
        # (p. ej. «capital» de «capital -borrador»); T es no indexable.
        if "-" in query:
            positive = cast(func.nullif(func.nullif(func.querytree(tsquery), "T"), ""), TSQUERY)
            body_match = body_vector.bool_op("@@")(positive) & mixed_match
            identity_match = case((positive.is_(None) | any_identity, mixed_match), else_=false())
        elif len(tokens) > 1:
            identity_match = case((any_identity, mixed_match), else_=false())

        def lane(vector, condition):
            rank = func.ts_rank(vector, tsquery).label("fts_rank")
            return (
                statement.with_only_columns(row_id.label("fts_id"), rank, maintain_column_froms=True)
                .where(condition).order_by(rank.desc(), row_id).limit(cap)
            )

        best: dict[int, float] = {}
        for fts_id, fts_rank in _rows(db, lane(body_vector, body_match)):
            best[int(fts_id)] = max(best.get(int(fts_id), 0.0), float(fts_rank or 0))
        identity_rows, identity_timed_out = self._lane_rows_with_deadline(
            db, lane(identity_vector, identity_match), IDENTITY_LANE_TIMEOUT_MS,
        )
        if identity_timed_out:
            self._identity_lane_degraded = True
            logger.warning(
                "identity FTS lane timed out after %sms; serving body hits only",
                IDENTITY_LANE_TIMEOUT_MS,
            )
        for fts_id, fts_rank in identity_rows:
            best[int(fts_id)] = max(best.get(int(fts_id), 0.0), float(fts_rank or 0))
        if not best:
            return statement.where(false())
        best_values = values(
            column("fts_id", Integer), column("fts_rank", Float), name="fts_best",
        ).data(sorted(best.items()))
        return statement.join(
            best_values, best_values.c.fts_id == row_id,
        ).order_by(best_values.c.fts_rank.desc(), row_id)

    @staticmethod
    def _allowed(entity_type: str, entity_types: set[str] | None) -> bool:
        return not entity_types or entity_type in entity_types

    def _candidates(
        self,
        db: Session,
        query: str,
        *,
        company: Company | None,
        entity_types: set[str] | None,
        collection_id: int | None,
        knowledge_document_filters: list[Any],
    ) -> list[SearchCandidate]:
        result: list[SearchCandidate] = []
        company_id = company.id if company else None
        if collection_id is None and not knowledge_document_filters:
            result.extend(self._company_corpus(db, query, company_id, entity_types))
        result.extend(
            self._knowledge_corpus(
                db,
                query,
                company_id,
                entity_types,
                collection_id=collection_id,
                knowledge_document_filters=knowledge_document_filters,
                company_ticker=company.ticker if company else None,
            )
        )
        return result

    def _hydrate_vector_candidates(
        self,
        db: Session,
        vector_rows: list[dict[str, Any]],
        *,
        company: Company | None,
        entity_types: set[str] | None,
        collection_id: int | None,
        knowledge_document_filters: list[Any] | None = None,
    ) -> list[SearchCandidate]:
        """Load canonical SQL records for Qdrant hits not returned by FTS."""
        ids_by_type: dict[str, set[int]] = {
            "document_chunk": set(),
            "knowledge_chunk": set(),
        }
        for row in vector_rows:
            entity_type = str(row.get("entity_type") or "")
            entity_id = row.get("entity_id")
            if (
                entity_type in ids_by_type
                and self._allowed(entity_type, entity_types)
                and isinstance(entity_id, int)
            ):
                ids_by_type[entity_type].add(entity_id)

        hydrated: list[SearchCandidate] = []
        document_ids = ids_by_type["document_chunk"]
        if document_ids and collection_id is None and not knowledge_document_filters:
            statement = (
                select(DocumentChunk, Document, Company)
                .join(Document, DocumentChunk.document_id == Document.id)
                .outerjoin(Company, Document.company_id == Company.id)
                .where(DocumentChunk.id.in_(document_ids))
            )
            if company is not None:
                statement = statement.where(Document.company_id == company.id)
            for chunk, document, row_company in db.execute(statement).all():
                hydrated.append(
                    SearchCandidate(
                        key=f"document_chunk:{chunk.id}",
                        entity_type="document_chunk",
                        entity_id=chunk.id,
                        title=document.title,
                        text=chunk.text,
                        company_id=document.company_id,
                        ticker=row_company.ticker if row_company else None,
                        source_type=document.source_type,
                        identity_terms=(document.source_type, row_company.name if row_company else None),
                        source_url=document.source_url,
                        status="active",
                        as_of=document.published_at or document.created_at,
                        metadata={
                            "document_id": document.id,
                            "chunk_index": chunk.chunk_index,
                            "semantic_indexed": chunk.qdrant_point_id is not None,
                        },
                    )
                )

        knowledge_ids = ids_by_type["knowledge_chunk"]
        if knowledge_ids:
            statement = (
                select(KnowledgeChunk, KnowledgeDocument, KnowledgeCollection)
                .join(
                    KnowledgeDocument,
                    KnowledgeChunk.knowledge_document_id == KnowledgeDocument.id,
                )
                .outerjoin(
                    KnowledgeCollection,
                    KnowledgeDocument.collection_id == KnowledgeCollection.id,
                )
                .where(
                    KnowledgeChunk.id.in_(knowledge_ids),
                    KnowledgeDocument.status == "ready",
                    KnowledgeDocument.metadata_["upload"]["is_latest"]
                    .as_boolean()
                    .is_not(False),
                    *(knowledge_document_filters or []),
                )
            )
            if collection_id is not None:
                statement = statement.where(KnowledgeDocument.collection_id == collection_id)
            if company is not None:
                statement = statement.where(KnowledgeDocument.ticker == company.ticker)
            for chunk, document, collection in db.execute(statement).all():
                hydrated.append(
                    SearchCandidate(
                        key=f"knowledge_chunk:{chunk.id}",
                        entity_type="knowledge_chunk",
                        entity_id=chunk.id,
                        title=document.title,
                        text=chunk.content,
                        ticker=document.ticker,
                        source_type=document.document_type,
                        source_url=document.source_url,
                        collection_id=document.collection_id,
                        collection=collection.name if collection else None,
                        identity_terms=(chunk.section_title, document.language, document.source_url,
                                        (document.metadata_ or {}).get("filename")),
                        status=document.status,
                        as_of=document.publication_date or document.created_at,
                        metadata={
                            "knowledge_document_id": document.id,
                            "chunk_index": chunk.chunk_index,
                            "page_number": chunk.page_number,
                            "source_locator": chunk.source_locator,
                            "author": document.author,
                            "document_type": document.document_type,
                            "semantic_indexed": chunk.qdrant_point_id is not None,
                        },
                    )
                )
        return hydrated

    def _company_corpus(
        self,
        db: Session,
        query: str,
        company_id: int | None,
        entity_types: set[str] | None,
    ) -> Iterable[SearchCandidate]:
        result: list[SearchCandidate] = []
        if self._allowed("document_chunk", entity_types):
            statement = (
                select(DocumentChunk, Document, Company)
                .join(Document, DocumentChunk.document_id == Document.id)
                .outerjoin(Company, Document.company_id == Company.id)
                .where(*tenant_filters(db, DocumentChunk, Document))
            )
            if company_id is not None:
                statement = statement.where(Document.company_id == company_id)
            statement = self._indexed_fts_with_identity(
                statement, DocumentChunk.text,
                [Document.title, Document.source_type, Company.ticker, Company.name],
                query, db, row_id=DocumentChunk.id,
            )
            for chunk, document, company in _rows(db, statement):
                result.append(
                    SearchCandidate(
                        key=f"document_chunk:{chunk.id}",
                        entity_type="document_chunk",
                        entity_id=chunk.id,
                        title=document.title,
                        text=chunk.text,
                        company_id=document.company_id,
                        ticker=company.ticker if company else None,
                        source_type=document.source_type,
                        identity_terms=(document.source_type, company.name if company else None),
                        source_url=document.source_url,
                        status="active",
                        as_of=document.published_at or document.created_at,
                        metadata={
                            "document_id": document.id,
                            "chunk_index": chunk.chunk_index,
                            "semantic_indexed": chunk.qdrant_point_id is not None,
                        },
                    )
                )
        result.extend(self._narrative_candidates(db, query, company_id, entity_types))
        result.extend(self._metric_candidates(db, query, company_id, entity_types))
        if self._allowed("decision", entity_types):
            statement = select(DecisionJournalEntry)
            if company_id is not None:
                statement = statement.where(DecisionJournalEntry.company_id == company_id)
            statement = self._fts(statement, DecisionJournalEntry.rationale, query, db).limit(300)
            for row in db.scalars(statement).all():
                result.append(
                    SearchCandidate(
                        key=f"decision:{row.id}",
                        entity_type="decision",
                        entity_id=row.id,
                        title=f"Decisión: {row.decision}",
                        text=f"{row.rationale} {' '.join(row.what_must_be_true)}",
                        company_id=row.company_id,
                        source_type="user",
                        status=row.status,
                        as_of=row.decision_date,
                    )
                )
        return result

    def _narrative_candidates(
        self,
        db: Session,
        query: str,
        company_id: int | None,
        entity_types: set[str] | None,
    ) -> list[SearchCandidate]:
        result: list[SearchCandidate] = []
        specs = (
            ("claim", Claim, Claim.statement),
            ("thesis_section", ThesisSection, ThesisSection.body),
            ("decision_lesson", DecisionLesson, DecisionLesson.lesson),
        )
        for entity_type, model, text_column in specs:
            if not self._allowed(entity_type, entity_types):
                continue
            statement = select(model)
            if company_id is not None:
                statement = statement.where(model.company_id == company_id)
            statement = self._fts(statement, text_column, query, db).limit(300)
            for row in db.scalars(statement).all():
                if entity_type == "claim":
                    title, text = row.statement[:160], row.statement
                elif entity_type == "thesis_section":
                    title, text = row.title, row.body
                else:
                    title = f"Lección de decisión: {row.taxonomy}"
                    text = " ".join(
                        (
                            row.expectation,
                            row.outcome,
                            row.deviation,
                            row.cause,
                            row.error,
                            row.lesson,
                            row.future_application,
                        )
                    )
                result.append(
                    SearchCandidate(
                        key=f"{entity_type}:{row.id}",
                        entity_type=entity_type,
                        entity_id=row.id,
                        title=title,
                        text=text,
                        company_id=row.company_id,
                        source_type=("user" if entity_type == "decision_lesson" else "research"),
                        status=row.status,
                        as_of=row.updated_at,
                    )
                )
        return result

    def _metric_candidates(
        self,
        db: Session,
        query: str,
        company_id: int | None,
        entity_types: set[str] | None,
    ) -> list[SearchCandidate]:
        result: list[SearchCandidate] = []
        for entity_type, model in (
            ("financial_fact", FinancialFact),
            ("calculated_metric", CalculatedMetric),
        ):
            if not self._allowed(entity_type, entity_types):
                continue
            # Sin indice tsvector sobre metric, el FTS barrido completo de
            # financial_facts (JOIN companies) costaba ~55s por busqueda aunque
            # ninguna metrica casara. Se resuelven primero los NOMBRES de
            # metrica candidatos con la MISMA condicion FTS sobre la columna
            # (consulta pequena: DISTINCT sobre un indice, no el barrido del
            # join) y solo si alguno casa se lanza el join, ya acotado por
            # metrica. ORDER BY determinista: con >500 filas el subconjunto
            # del LIMIT era arbitrario.
            matching_metrics = self._matching_metric_names(db, model, query)
            if not matching_metrics:
                continue
            statement = (
                select(model, Company)
                .join(Company, model.company_id == Company.id)
                .where(model.metric.in_(matching_metrics))
            )
            if company_id is not None:
                statement = statement.where(model.company_id == company_id)
            statement = statement.order_by(model.metric, model.id).limit(500)
            for row, row_company in _rows(db, statement):
                result.append(
                    SearchCandidate(
                        key=f"{entity_type}:{row.id}",
                        entity_type=entity_type,
                        entity_id=row.id,
                        title=f"{row_company.ticker} {row.metric} {row.period}",
                        text=f"{row.metric} {row.value} {row.unit} {row.period}",
                        company_id=row.company_id,
                        ticker=row_company.ticker,
                        source_type=getattr(row, "source_type", "calculation"),
                        status=getattr(row, "status", "verified"),
                        as_of=row.updated_at,
                        metadata={
                            "period": row.period,
                            "value": str(row.value),
                            "unit": row.unit,
                        },
                    )
                )
        return result

    def _matching_metric_names(self, db: Session, model: Any, query: str) -> list[str]:
        """Nombres de metrica del tenant que casan con la consulta FTS.

        Para ``financial_facts`` en PostgreSQL el DISTINCT con el ``@@`` evaluaba
        ``to_tsvector`` sobre CADA fila del tenant (sin indice FTS sobre metric):
        con millones de filas era la parte dominante del corpus. Aqui se saltan
        los duplicados con una sonda por metrica sobre ``ix_facts_tenant_metric``
        (0122; mismo patron que ``screener_service._distinct_facts_metrics``) y el
        FTS se evalua solo sobre los nombres distintos (decenas). Mismo conjunto
        de nombres que el DISTINCT. Sin contexto de tenant o fuera de PostgreSQL
        se conserva la consulta anterior.

        A22: calculated_metrics entra en el mismo recorrido. En produccion
        (main-753d707d, 2,69 M filas / 2,9 GB) el DISTINCT con @@ tardo
        37,7 s y la busqueda 40,5 s; el indice parcial
        ix_calc_metrics_tenant_metric_ok no sirve porque filtra
        status='ok' y aqui un nombre solo en filas no-ok sigue siendo
        candidato. El salto usa ix_calc_metrics_tenant_metric (0173).
        """
        tenant_id = db.info.get("tenant_id")
        if (
            model in (FinancialFact, CalculatedMetric)
            and tenant_id is not None
            and db.bind
            and db.bind.dialect.name == "postgresql"
        ):
            table = model.__table__
            seed = (
                select(table.c.metric)
                .where(table.c.tenant_id == tenant_id)
                .order_by(table.c.metric)
                .limit(1)
            )
            walk = select(seed.subquery().c.metric).cte("metric_walk", recursive=True)
            probe = table.alias("probe")
            next_metric = (
                select(probe.c.metric)
                .where(probe.c.tenant_id == tenant_id, probe.c.metric > walk.c.metric)
                .order_by(probe.c.metric)
                .limit(1)
                .scalar_subquery()
            )
            walk = walk.union_all(select(next_metric).where(walk.c.metric.is_not(None)))
            statement = self._fts(
                select(walk.c.metric).where(walk.c.metric.is_not(None)),
                walk.c.metric,
                query,
                db,
            )
            return [row[0] for row in db.execute(statement).all()]
        return list(
            db.scalars(self._fts(select(model.metric).distinct(), model.metric, query, db)).all()
        )

    def _knowledge_corpus(
        self,
        db: Session,
        query: str,
        company_id: int | None,
        entity_types: set[str] | None,
        *,
        collection_id: int | None,
        knowledge_document_filters: list[Any],
        company_ticker: str | None = None,
    ) -> Iterable[SearchCandidate]:
        result: list[SearchCandidate] = []
        if self._allowed("knowledge_chunk", entity_types):
            statement = (
                select(KnowledgeChunk, KnowledgeDocument, KnowledgeCollection)
                .join(
                    KnowledgeDocument,
                    KnowledgeChunk.knowledge_document_id == KnowledgeDocument.id,
                )
                .outerjoin(
                    KnowledgeCollection,
                    KnowledgeDocument.collection_id == KnowledgeCollection.id,
                )
            )
            # Solo documentos con texto extraído (ready): un documento en
            # cola/procesando/fallido puede tener fragmentos parciales y
            # presentarlos como evidencia completa contradice su estado.
            # La lista de documentos de Biblioteca sí lo sigue mostrando
            # para gestionarlo; el buscador de fragmentos no.
            statement = statement.where(
                *tenant_filters(db, KnowledgeChunk, KnowledgeDocument),
                KnowledgeDocument.status == "ready",
                # La versión sustituida (is_latest=false) no es buscable:
                # sus fragmentos son la copia vieja del documento vigente
                # y salían duplicados en los resultados.
                KnowledgeDocument.metadata_["upload"]["is_latest"]
                .as_boolean()
                .is_not(False),
                *knowledge_document_filters,
            )
            if collection_id is not None:
                statement = statement.where(KnowledgeDocument.collection_id == collection_id)
            if company_ticker is not None:
                # El filtro de empresa también vale para la Biblioteca: con
                # ticker=ACME no salen cartas de otra empresa ni documentos
                # sin empresa asociada (KnowledgeDocument.ticker se guarda
                # normalizado en mayúsculas).
                statement = statement.where(KnowledgeDocument.ticker == company_ticker)
            statement = self._indexed_fts_with_identity(
                statement, KnowledgeChunk.content,
                [
                    KnowledgeChunk.section_title, KnowledgeDocument.title, KnowledgeDocument.author,
                    KnowledgeDocument.ticker, KnowledgeDocument.document_type, KnowledgeDocument.language,
                    *self._fts_url_identity(KnowledgeDocument.source_url, db),
                    KnowledgeDocument.metadata_["filename"].as_string(),
                    KnowledgeCollection.name,
                ],
                query, db, row_id=KnowledgeChunk.id,
            )
            for chunk, document, collection in _rows(db, statement):
                result.append(
                    SearchCandidate(
                        key=f"knowledge_chunk:{chunk.id}",
                        entity_type="knowledge_chunk",
                        entity_id=chunk.id,
                        title=document.title,
                        text=chunk.content,
                        ticker=document.ticker,
                        source_type=document.document_type,
                        source_url=document.source_url,
                        collection_id=document.collection_id,
                        collection=collection.name if collection else None,
                        identity_terms=(chunk.section_title, document.language, document.source_url),
                        status=document.status,
                        as_of=document.publication_date or document.created_at,
                        metadata={
                            "knowledge_document_id": document.id,
                            "chunk_index": chunk.chunk_index,
                            "page_number": chunk.page_number,
                            "source_locator": chunk.source_locator,
                            "author": document.author,
                            "document_type": document.document_type,
                            "filename": (document.metadata_ or {}).get("filename"),
                            "semantic_indexed": chunk.qdrant_point_id is not None,
                        },
                    )
                )
        result.extend(self._principle_candidates(
            db, query, company_id, entity_types, collection_id,
            knowledge_document_filters=knowledge_document_filters,
        ))
        if not knowledge_document_filters:
            result.extend(self._case_candidates(db, query, company_id, entity_types, collection_id))
        return result

    def _principle_candidates(
        self,
        db: Session,
        query: str,
        company_id: int | None,
        entity_types: set[str] | None,
        collection_id: int | None,
        *,
        knowledge_document_filters: list[Any] | None = None,
    ) -> list[SearchCandidate]:
        if not self._allowed("investment_principle", entity_types):
            return []
        statement = (
            select(InvestmentPrinciple, KnowledgeDocument, KnowledgeCollection)
            .join(
                KnowledgeDocument,
                InvestmentPrinciple.knowledge_document_id == KnowledgeDocument.id,
            )
            .outerjoin(
                KnowledgeCollection,
                InvestmentPrinciple.collection_id == KnowledgeCollection.id,
            )
        )
        # Solo principios aprobados de documentos listos: los propuestos
        # (miles pendientes de revisión), rechazados, fusionados o
        # sustituidos no son evidencia y contaminaban la búsqueda como si
        # ya estuvieran curados. Su sitio es la pestaña de principios.
        statement = statement.where(
            *tenant_filters(db, InvestmentPrinciple, KnowledgeDocument),
            InvestmentPrinciple.status == "approved",
            KnowledgeDocument.status == "ready",
            KnowledgeDocument.metadata_["upload"]["is_latest"]
            .as_boolean()
            .is_not(False),
        )
        if knowledge_document_filters:
            statement = statement.where(*knowledge_document_filters)
        if collection_id is not None:
            statement = statement.where(InvestmentPrinciple.collection_id == collection_id)
        if company_id is not None:
            statement = statement.where(
                json_list_contains(
                    InvestmentPrinciple.applies_to_company_ids,
                    company_id,
                    db.bind.dialect.name if db.bind else None,
                )
            )
        statement = self._indexed_fts_with_identity(
            statement, InvestmentPrinciple.principle,
            [InvestmentPrinciple.exact_fragment, InvestmentPrinciple.author, InvestmentPrinciple.category,
             KnowledgeDocument.title, KnowledgeDocument.author, KnowledgeDocument.ticker],
            query, db, row_id=InvestmentPrinciple.id,
        )
        result = []
        for row, document, collection in _rows(db, statement):
            result.append(
                SearchCandidate(
                    key=f"investment_principle:{row.id}",
                    entity_type="investment_principle",
                    entity_id=row.id,
                    title=f"Principle: {row.category}",
                    identity_terms=(document.title, document.author),
                    text=" ".join(
                        (
                            row.principle,
                            row.exact_fragment,
                            *row.application_conditions,
                            *row.exceptions,
                        )
                    ),
                    ticker=document.ticker,
                    source_type=document.document_type,
                    source_url=document.source_url,
                    collection_id=row.collection_id,
                    collection=collection.name if collection else None,
                    status=row.status,
                    as_of=row.approved_at or row.created_at,
                    metadata={
                        "author": row.author,
                        "page_number": row.page_number,
                        "knowledge_document_id": row.knowledge_document_id,
                        "document_type": document.document_type,
                    },
                )
            )
        return result

    def _case_candidates(
        self,
        db: Session,
        query: str,
        company_id: int | None,
        entity_types: set[str] | None,
        collection_id: int | None,
    ) -> list[SearchCandidate]:
        if not self._allowed("investment_case", entity_types):
            return []
        statement = select(InvestmentCaseStudy, KnowledgeCollection).outerjoin(
            KnowledgeCollection,
            InvestmentCaseStudy.collection_id == KnowledgeCollection.id,
        )
        if collection_id is not None:
            statement = statement.where(InvestmentCaseStudy.collection_id == collection_id)
        if company_id is not None:
            statement = statement.where(InvestmentCaseStudy.company_id == company_id)
        statement = self._fts(statement, InvestmentCaseStudy.summary, query, db).limit(300)
        result = []
        for row, collection in _rows(db, statement):
            result.append(
                SearchCandidate(
                    key=f"investment_case:{row.id}",
                    entity_type="investment_case",
                    entity_id=row.id,
                    title=row.title,
                    text=" ".join((row.summary, row.outcome, *row.lessons)),
                    company_id=row.company_id,
                    source_type="historical_case",
                    collection_id=row.collection_id,
                    collection=collection.name if collection else None,
                    status=row.status,
                    as_of=row.updated_at,
                    metadata={"period": row.period, "sector": row.sector},
                )
            )
        return result
