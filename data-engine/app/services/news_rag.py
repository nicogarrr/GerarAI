"""Noticias en Qdrant (W-G2): ingesta, busqueda con decay y poda por TTL.

Costura propia: este modulo es el unico que escribe/lee la coleccion de
noticias. Reutiliza ``KnowledgeStore`` y ``LocalEmbedder`` del RAG de
conocimiento (misma geometria denso+sparse) pero NO toca ese modulo: la
unificacion de los RAG es de W-G3 y la migracion de embeddings de W-G4.
La geometria sigue ``knowledge_rag_dense_model`` / ``knowledge_rag_dense_dims``;
cambiar el modelo exige coleccion nueva, igual que en knowledge_rag.

Reglas fail-closed:

- Solo entra en Qdrant la noticia con ``date_source`` verificado
  (``metadata.date_source`` en ``{"source", "gdelt_first_seen"}``, la misma
  semantica que ``ensure_news`` en ``news_service.py``: fecha de publicacion
  de la fuente, o primera deteccion GDELT). Con ``ingested_at_fallback`` o
  ``unknown`` la fecha es la de ingesta y NUNCA se promociona a fecha de
  fuente: esa noticia no se indexa (el decay y el TTL serian mentira).
- Solo fuentes de feed: se excluyen ``seed`` / ``manual`` / ``test`` /
  ``dummy`` / ``placeholder`` (el mismo conjunto del indice de salud de
  ``news_events``). La dedup por URL + titulo + gate Jev >= 0,85 ya la hace
  la ingesta de feeds; aqui el upsert es idempotente por ``news_id``
  (mismo punto en cada reingesta).
- TTL/decay por fecha: un punto mas viejo que ``news_rag_max_age_days``
  no se devuelve en busqueda (``expired``) y ``prune_expired_news`` lo
  borra de la coleccion. El peso de frescura es ``0.5 ** (edad /
  half_life)`` y multiplica la puntuacion RRF, nunca la sustituye.
- Sin Qdrant, sin flag o ante cualquier fallo, la ingesta devuelve
  ``status`` explicito y la valoracion sigue con el pack desde BD
  (ver ``news_valuation.py``): nada de esto inventa senal.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from functools import lru_cache
from typing import TYPE_CHECKING, Any, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import Company, NewsEvent

if TYPE_CHECKING:
    from app.services.knowledge_rag.embedding import LocalEmbedder
    from app.services.knowledge_rag.store import KnowledgeStore

logger = logging.getLogger(__name__)

#: Fecha de la noticia verificada contra la fuente. ``source`` = fecha de
#: publicacion del feed; ``gdelt_first_seen`` = primera deteccion GDELT
#: (declarado en feed_ingestion_service.py). Cualquier otro valor
#: (``ingested_at_fallback``, ``unknown`` o ausente) NO es verificable.
VERIFIED_DATE_SOURCES = frozenset({"source", "gdelt_first_seen"})

#: Fuentes que no son feed y nunca entran en el RAG de noticias.
NON_FEED_SOURCES = frozenset({"seed", "manual", "test", "dummy", "placeholder"})

#: Namespace estable para los ids de punto: reingestar la misma noticia
#: actualiza el mismo punto en vez de duplicarlo.
_NEWS_NS = uuid.UUID("9c4a2b1e-7f3d-5a42-8b19-2e6d5c4a9017")

DEFAULT_COLLECTION = "news_rag_v1"
DEFAULT_MAX_AGE_DAYS = 90
DEFAULT_HALF_LIFE_DAYS = 30.0
DEFAULT_TOP_K = 5
MAX_EMBED_TEXT_CHARS = 4000


class NewsRagDisabled(RuntimeError):
    """El RAG de noticias esta apagado (NEWS_RAG_ENABLED=false)."""


class EmbedderLike(Protocol):
    dims: int

    def dense_docs(self, texts: list[str]) -> list[list[float]]: ...

    def dense_query(self, text: str) -> list[float]: ...

    def sparse_docs(self, texts: list[Any]) -> list[Any]: ...

    def sparse_query(self, text: str) -> Any: ...


class StoreLike(Protocol):
    """Subconjunto de KnowledgeStore que usa este modulo (duck-typing)."""

    client: Any
    collection: str

    def ensure_collection(self) -> None: ...

    def upsert(
        self,
        ids: list[str],
        dense: list[list[float]],
        sparse: list[Any],
        payloads: list[dict[str, Any]],
    ) -> None: ...

    def search_dense(self, vector: list[float], query_filter: Any, limit: int) -> list[Any]: ...

    def search_sparse(self, vector: Any, query_filter: Any, limit: int) -> list[Any]: ...


@dataclass(frozen=True)
class NewsHit:
    """Una noticia recuperada, con su frescura y su procedencia."""

    news_id: int
    title: str
    text: str
    source: str
    url: str | None
    published_date: date | None
    date_source: str
    decay_weight: float | None
    score: float
    materiality_score: int
    impact_direction: str
    event_type: str
    requires_update: bool
    affected_thesis: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "news_id": self.news_id,
            "title": self.title,
            "text": self.text,
            "source": self.source,
            "url": self.url,
            "published_date": self.published_date.isoformat() if self.published_date else None,
            "date_source": self.date_source,
            "decay_weight": self.decay_weight,
            "score": round(self.score, 4),
            "materiality_score": self.materiality_score,
            "impact_direction": self.impact_direction,
            "event_type": self.event_type,
            "requires_update": self.requires_update,
            "affected_thesis": self.affected_thesis,
        }


def date_source_of(event: NewsEvent) -> str:
    """``date_source`` tal como lo guardo la ingesta; ``unknown`` si falta."""
    meta = getattr(event, "metadata_", None) or {}
    value = meta.get("date_source")
    return value if isinstance(value, str) and value else "unknown"


def has_verified_date(event: NewsEvent) -> bool:
    return date_source_of(event) in VERIFIED_DATE_SOURCES


def decay_weight(age_days: float, half_life_days: float) -> float:
    """Peso de frescura: 1 el dia de publicacion, 0,5 tras una half-life."""
    if half_life_days <= 0:
        raise ValueError("half_life_days must be > 0")
    if age_days <= 0:
        return 1.0
    return 0.5 ** (age_days / half_life_days)


def is_expired(published: date | datetime | None, *, as_of: date, max_age_days: int) -> bool:
    if published is None:
        return True
    day = published.date() if isinstance(published, datetime) else published
    return (as_of - day).days > max_age_days


def news_point_id(news_id: int) -> str:
    return str(uuid.uuid5(_NEWS_NS, f"news:{news_id}"))


def embed_text_for(event: NewsEvent) -> str:
    """Texto indexado: titular + resumen, sin inventar nada."""
    title = (event.title or "").strip()
    summary = (event.summary or "").strip()
    text = f"{title}\n{summary}".strip() if summary else title
    return text[:MAX_EMBED_TEXT_CHARS]


def build_news_payload(event: NewsEvent, *, tenant_id: int | None, ticker: str | None) -> dict[str, Any]:
    """Payload de Qdrant: procedencia completa + campos filtrables."""
    published = event.date.date() if isinstance(event.date, datetime) else event.date
    return {
        "tenant_id": tenant_id,
        "corpus": "news",
        "doc_type": "news",
        "news_id": event.id,
        "company_id": event.company_id,
        "ticker": ticker,
        "title": event.title,
        "text": embed_text_for(event),
        "source": event.source,
        "source_uri": event.url,
        "published_date": published.isoformat() if published else None,
        "published_ord": published.toordinal() if published else None,
        "date_source": date_source_of(event),
        "materiality_score": event.materiality_score,
        "impact_direction": event.impact_direction,
        "event_type": event.event_type,
        "requires_update": bool(event.requires_update),
        "affected_thesis": bool(event.affected_thesis),
    }


def _tenant_id_of(db: Session) -> int | None:
    raw = db.info.get("tenant_id")
    return raw if isinstance(raw, int) else None


@lru_cache(maxsize=4)
def _qdrant_client(url: str):
    from qdrant_client import QdrantClient

    return QdrantClient(url=url)


def make_news_store(settings: Any) -> KnowledgeStore:
    """Store sobre la coleccion de noticias (geometria del RAG de conocimiento)."""
    from app.services.knowledge_rag.store import KnowledgeStore

    return KnowledgeStore(
        _qdrant_client(settings.qdrant_url),
        settings.news_rag_collection,
        dims=settings.knowledge_rag_dense_dims,
    )


def make_news_embedder(settings: Any) -> LocalEmbedder:
    """Embedder compartido con el RAG de conocimiento (mismo modelo/dims)."""
    from app.services.knowledge_rag.embedding import LocalEmbedder

    return LocalEmbedder(
        settings.knowledge_rag_dense_model,
        settings.rag_sparse_model,
        dims=settings.knowledge_rag_dense_dims,
    )


def ensure_news_collection(store: StoreLike) -> None:
    """Crea la coleccion si falta + indices propios de noticias.

    ``KnowledgeStore.ensure_collection`` ya indexa ``tenant_id``,
    ``published_ord`` y ``corpus``; aqui se anaden ``company_id``,
    ``news_id`` y ``date_source`` (filtros de busqueda y poda). Un indice
    que no se puede crear no bloquea la ingesta: queda en el log.
    """
    from qdrant_client.models import PayloadSchemaType

    store.ensure_collection()
    for key, schema in {
        "company_id": PayloadSchemaType.INTEGER,
        "news_id": PayloadSchemaType.INTEGER,
        "date_source": PayloadSchemaType.KEYWORD,
    }.items():
        try:
            store.client.create_payload_index(store.collection, field_name=key, field_schema=schema)
        except Exception:  # noqa: BLE001 - indice opcional, la busqueda sigue sin el
            logger.warning("news_rag: no se pudo crear el indice %s", key, exc_info=True)


def ingest_news_to_rag(
    db: Session,
    *,
    settings: Any | None = None,
    store: StoreLike | None = None,
    embedder: EmbedderLike | None = None,
    tickers: list[str] | None = None,
    limit: int = 200,
    as_of: date | None = None,
) -> dict[str, Any]:
    """Ingiere en Qdrant las noticias recientes de la BD (fuente de verdad).

    Lee ``NewsEvent`` dentro de la ventana de TTL y upserta un punto por
    noticia (idempotente). Devuelve estadisticas con los motivos de salto;
    no lanza por noticias descartadas. Con el flag apagado devuelve
    ``status=disabled`` sin tocar Qdrant ni la BD.
    """
    from app.core.config import get_settings

    s = settings or get_settings()
    if not getattr(s, "news_rag_enabled", False):
        return {"status": "disabled", "indexed": 0, "skipped": {}}
    today = as_of or date.today()
    max_age = int(getattr(s, "news_rag_max_age_days", DEFAULT_MAX_AGE_DAYS))
    from datetime import timedelta

    # Ventana por fecha de evento (la de ingesta solo se usa para ordenar;
    # la fecha verificada se exige despues, punto por punto).
    cutoff_dt = datetime(today.year, today.month, today.day, tzinfo=UTC) - timedelta(days=max_age)
    stmt = select(NewsEvent).where(
        NewsEvent.company_id.is_not(None),
        NewsEvent.date >= cutoff_dt,
        *tenant_filters(db, NewsEvent),
    )
    if tickers:
        from sqlalchemy import func

        wanted = {t.upper() for t in tickers}
        company_ids = [
            c.id
            for c in db.scalars(select(Company).where(func.upper(Company.ticker).in_(sorted(wanted)))).all()
        ]
        if not company_ids:
            return {"status": "ok", "indexed": 0, "skipped": {"unknown_ticker": len(tickers)}}
        stmt = stmt.where(NewsEvent.company_id.in_(company_ids))
    stmt = stmt.order_by(NewsEvent.date.desc()).limit(limit)
    events = list(db.scalars(stmt).all())
    tickers_by_company = {
        c.id: c.ticker
        for c in db.scalars(
            select(Company).where(Company.id.in_({e.company_id for e in events if e.company_id}))
        ).all()
    }
    tenant_id = _tenant_id_of(db)
    skipped: dict[str, int] = {}
    eligible: list[NewsEvent] = []
    for event in events:
        if (event.source or "") in NON_FEED_SOURCES:
            skipped["non_feed_source"] = skipped.get("non_feed_source", 0) + 1
        elif not has_verified_date(event):
            skipped["unverified_date"] = skipped.get("unverified_date", 0) + 1
        elif is_expired(event.date, as_of=today, max_age_days=max_age):
            skipped["expired"] = skipped.get("expired", 0) + 1
        elif not embed_text_for(event):
            skipped["empty_text"] = skipped.get("empty_text", 0) + 1
        else:
            eligible.append(event)
    if not eligible:
        return {"status": "ok", "indexed": 0, "skipped": skipped}
    store = store or make_news_store(s)
    embedder = embedder or make_news_embedder(s)
    ensure_news_collection(store)
    texts = [embed_text_for(e) for e in eligible]
    dense = embedder.dense_docs(texts)
    sparse = embedder.sparse_docs(texts)
    payloads = [
        build_news_payload(e, tenant_id=tenant_id, ticker=tickers_by_company.get(e.company_id))
        for e in eligible
    ]
    store.upsert(
        [news_point_id(e.id) for e in eligible],
        dense,
        sparse,
        payloads,
    )
    return {"status": "ok", "indexed": len(eligible), "skipped": skipped}


def _rrf_fuse(ranked_lists: list[list[Any]], *, k: int) -> dict[str, float]:
    """Fusion RRF (misma semantica que el RAG de conocimiento, k=60)."""
    fused: dict[str, float] = {}
    for ranked in ranked_lists:
        for rank, point in enumerate(ranked):
            pid = str(point.id)
            fused[pid] = fused.get(pid, 0.0) + 1.0 / (k + rank + 1)
    return fused


def search_news(
    store: StoreLike,
    embedder: EmbedderLike,
    *,
    tenant_id: int | None,
    company_id: int,
    query_text: str,
    as_of: date | None = None,
    top_k: int = DEFAULT_TOP_K,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
    half_life_days: float = DEFAULT_HALF_LIFE_DAYS,
    rrf_k: int = 60,
    candidates: int = 50,
) -> list[NewsHit]:
    """Busca noticias de una empresa: hibrido denso+sparse, RRF y decay.

    Solo puntos con fecha verificada dentro de la ventana de TTL; el peso
    de frescura multiplica la puntuacion RRF. Sin candidatos devuelve [].
    """
    from qdrant_client.models import FieldCondition, Filter, MatchValue, Range

    today = as_of or date.today()
    cutoff_ord = today.toordinal() - max_age_days
    must: list[Any] = [
        FieldCondition(key="corpus", match=MatchValue(value="news")),
        FieldCondition(key="company_id", match=MatchValue(value=company_id)),
        FieldCondition(key="published_ord", range=Range(gte=cutoff_ord)),
    ]
    if tenant_id is not None:
        must.append(FieldCondition(key="tenant_id", match=MatchValue(value=tenant_id)))
    query_filter = Filter(must=must)
    dense_hits = store.search_dense(embedder.dense_query(query_text), query_filter, candidates)
    sparse_hits = store.search_sparse(embedder.sparse_query(query_text), query_filter, candidates)
    fused = _rrf_fuse([dense_hits, sparse_hits], k=rrf_k)
    by_id = {str(p.id): p for p in dense_hits + sparse_hits}
    hits: list[NewsHit] = []
    for pid, score in fused.items():
        point = by_id.get(pid)
        if point is None:
            continue
        payload = point.payload or {}
        if payload.get("date_source") not in VERIFIED_DATE_SOURCES:
            continue
        published_raw = payload.get("published_date")
        try:
            published = date.fromisoformat(published_raw) if published_raw else None
        except ValueError:
            continue
        if published is None or is_expired(published, as_of=today, max_age_days=max_age_days):
            continue
        age_days = (today - published).days
        decay = decay_weight(float(age_days), half_life_days)
        hits.append(
            NewsHit(
                news_id=int(payload.get("news_id") or 0),
                title=str(payload.get("title") or ""),
                text=str(payload.get("text") or ""),
                source=str(payload.get("source") or ""),
                url=payload.get("source_uri"),
                published_date=published,
                date_source=str(payload.get("date_source")),
                decay_weight=round(decay, 4),
                score=score * decay,
                materiality_score=int(payload.get("materiality_score") or 0),
                impact_direction=str(payload.get("impact_direction") or "neutral"),
                event_type=str(payload.get("event_type") or "unknown"),
                requires_update=bool(payload.get("requires_update")),
                affected_thesis=bool(payload.get("affected_thesis")),
            )
        )
    hits.sort(key=lambda h: h.score, reverse=True)
    return hits[:top_k]


def prune_expired_news(
    store: StoreLike,
    *,
    as_of: date | None = None,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
) -> dict[str, Any]:
    """Borra de la coleccion los puntos mas viejos que el TTL (sin fecha
    verificada no hay punto que borrar: nunca se indexaron)."""
    from qdrant_client.models import FieldCondition, Filter, FilterSelector, MatchValue, Range

    today = as_of or date.today()
    cutoff_ord = today.toordinal() - max_age_days
    store.client.delete(
        store.collection,
        points_selector=FilterSelector(
            filter=Filter(
                must=[
                    FieldCondition(key="corpus", match=MatchValue(value="news")),
                    FieldCondition(key="published_ord", range=Range(lt=cutoff_ord)),
                ]
            )
        ),
        wait=True,
    )
    return {"status": "ok", "cutoff_ord": cutoff_ord, "max_age_days": max_age_days}


def make_rag_searcher(
    store: StoreLike,
    embedder: EmbedderLike,
    *,
    tenant_id: int | None,
    company: Company,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
    half_life_days: float = DEFAULT_HALF_LIFE_DAYS,
    top_k: int = DEFAULT_TOP_K,
) -> Callable[[], list[NewsHit]]:
    """Adaptador sin argumentos para ``news_valuation``: busca noticias de
    la empresa por ticker + nombre (la consulta es solo texto de busqueda,
    no una afirmacion)."""

    def _search() -> list[NewsHit]:
        query = " ".join(p for p in [getattr(company, "ticker", None), getattr(company, "name", None)] if p)
        return search_news(
            store,
            embedder,
            tenant_id=tenant_id,
            company_id=company.id,
            query_text=query or (company.ticker or ""),
            top_k=top_k,
            max_age_days=max_age_days,
            half_life_days=half_life_days,
        )

    return _search
