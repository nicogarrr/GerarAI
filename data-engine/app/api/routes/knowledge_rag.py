"""API del RAG de conocimiento profesional (cartas, libros, memos).

Apagada por defecto (KNOWLEDGE_RAG_ENABLED=false, config.py): el piloto de
2026-12-07 no pasa los listones, asi que el flag es el kill-switch: a false
la API responde 503 y el actor rechaza el trabajo.
No sube bytes: la ingesta nombra un fichero RELATIVO al inbox del servidor,
que el actor lee tras comprobar disco.
"""

from __future__ import annotations

import hmac
import logging
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings, get_settings
from app.core.database import SessionLocal, get_db
from app.models import KnowledgeChunk, KnowledgeDocument
from app.models.knowledge_rag import KnowledgeRagSource
from app.services.knowledge_rag import query_translation, runtime
from app.services.knowledge_rag.domain import DocType, SourceMetadata, SourceMetadataError
from app.services.knowledge_rag.ingest import (
    InboxPathError,
    InsufficientDisk,
    check_disk,
    mark_failed,
    parent_resolver,
    register_source,
    resolve_inbox_path,
)
from app.services.knowledge_rag.retrieval import search_knowledge
from app.services.knowledge_rag.store import SearchFilters

router = APIRouter()
_logger = logging.getLogger(__name__)


def _enabled():
    try:
        return runtime.require_enabled()
    except runtime.KnowledgeRagDisabled as exc:
        raise HTTPException(status_code=503, detail="Knowledge RAG is disabled") from exc


class SourceCreate(BaseModel):
    path: str = Field(min_length=1, max_length=500, description="Relativo al inbox del servidor")
    title: str = Field(min_length=1, max_length=500)
    source_uri: str = Field(min_length=1, max_length=1000)
    language: Literal["en", "es"]
    doc_type: DocType
    rights: Literal["public_domain", "open_license", "owner_licensed", "private_use", "unknown"] = "unknown"
    author: str | None = Field(default=None, max_length=300)
    published_date: date | None = None
    as_of: date | None = None


class QueryRequest(BaseModel):
    query: str = Field(min_length=2, max_length=1000)
    top_k: int = Field(default=6, ge=1, le=20)
    corpus: Literal["evergreen", "dated", "any"] = "evergreen"
    authors: list[str] = Field(default_factory=list, max_length=20)
    languages: list[Literal["en", "es"]] = Field(default_factory=list)
    doc_types: list[DocType] = Field(default_factory=list)
    source_ids: list[int] = Field(default_factory=list, max_length=50)
    published_from: date | None = None
    published_to: date | None = None
    as_of_from: date | None = None
    as_of_to: date | None = None
    include_context: bool = True


def _source(row: KnowledgeRagSource) -> dict:
    return {
        "id": row.id,
        "sha256": row.sha256,
        "title": row.title,
        "author": row.author,
        "doc_type": row.doc_type,
        "corpus": row.corpus,
        "language": row.language,
        "rights": row.rights,
        "status": row.status,
        "extractor": row.extractor,
        "parents": row.parent_count,
        "chunks": row.chunk_count,
        "warnings": row.warnings or [],
        "error": row.error,
        "indexed_at": row.indexed_at.isoformat() if row.indexed_at else None,
    }


def _require_tenant_id(db: Session) -> int:
    tenant_id = db.info.get("tenant_id")
    if type(tenant_id) is not int or tenant_id <= 0:
        raise HTTPException(status_code=401, detail="Se requiere una sesión con tenant")
    return tenant_id


@router.get("/sources")
def list_sources(db: Session = Depends(get_db)) -> list[dict]:
    _enabled()
    _require_tenant_id(db)
    rows = db.scalars(select(KnowledgeRagSource).order_by(KnowledgeRagSource.id.desc()).limit(200))
    return [_source(r) for r in rows]


@router.get("/sources/{source_id}")
def get_source(source_id: int, db: Session = Depends(get_db)) -> dict:
    _enabled()
    _require_tenant_id(db)
    row = db.get(KnowledgeRagSource, source_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Source not found")
    return _source(row)


@router.post("/sources")
def create_source(payload: SourceCreate, request: Request, db: Session = Depends(get_db)) -> dict:
    settings = _enabled()
    operator_token = settings.knowledge_rag_ingest_operator_token.get_secret_value()
    supplied_token = request.headers.get("X-Knowledge-Ingest-Token", "")
    tenant_id = db.info.get("tenant_id")
    user_id = db.info.get("user_id")
    if (
        len(operator_token) < 32
        or not hmac.compare_digest(operator_token.encode(), supplied_token.encode())
        or type(tenant_id) is not int
        or tenant_id <= 0
        or not isinstance(user_id, str)
        or not user_id.strip()
    ):
        raise HTTPException(status_code=403, detail="Alta de fuentes reservada a operación")
    try:
        inbox = settings.knowledge_rag_inbox_dir.resolve()
        # Nunca se admiten rutas del inbox de exportaciones internas ni otros tenants.
        staging = inbox / "operator" / f"tenant-{tenant_id}"
        if staging.resolve() != staging or ".." in Path(payload.path).parts:
            raise InboxPathError("invalid operator staging path")
        path = resolve_inbox_path(staging, payload.path, settings.knowledge_rag_max_file_mb)
        relative_path = path.relative_to(inbox).as_posix()
        check_disk(settings.knowledge_rag_inbox_dir, settings.knowledge_rag_min_free_gb)
        meta = SourceMetadata(
            title=payload.title.strip(),
            source_uri=payload.source_uri.strip(),
            language=payload.language,
            doc_type=payload.doc_type,
            # CBR-01: los derechos los deriva el servidor, nunca el cliente.
            # Aceptar public_domain/open_license del payload marcaba
            # public_shared=True y publicaba el fichero a todos los tenants.
            rights="private_use",
            author=(payload.author or "").strip() or None,
            published_date=payload.published_date,
            as_of=payload.as_of,
        )
        result = register_source(
            db, path=path, relative_path=relative_path, meta=meta, tenant_id=tenant_id
        )
    except (InboxPathError, SourceMetadataError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except InsufficientDisk as exc:
        raise HTTPException(status_code=507, detail=str(exc)) from exc
    source = result.source
    if not result.created:
        if (
            source.rights != "private_use"
            or source.filename != relative_path
            or (source.status != "failed" and not _processing_abandoned(source))
        ):
            return {**_source(source), "deduplicated": True, "requeued": False}
        # Reintento explicito y seguro: mismos bytes de una fuente fallida.
        source.status = "queued"
        source.error = None
        db.commit()
    return {**_source(_dispatch(db, source)), "deduplicated": not result.created, "requeued": not result.created}


# El actor corta cada entrega a INGEST_TIME_LIMIT_MS (1 h); pasado el doble, un
# ``processing`` sin actividad es un proceso muerto (SIGKILL/OOM), no trabajo vivo.
PROCESSING_ABANDONED_AFTER = timedelta(milliseconds=2 * runtime.INGEST_TIME_LIMIT_MS)


def _processing_abandoned(source: KnowledgeRagSource, now: datetime | None = None) -> bool:
    if source.status != "processing":
        return False
    touched = source.updated_at
    if touched is None:
        return False
    if touched.tzinfo is None:
        touched = touched.replace(tzinfo=UTC)
    return (now or datetime.now(UTC)) - touched > PROCESSING_ABANDONED_AFTER


def _dispatch(db: Session, source: KnowledgeRagSource) -> KnowledgeRagSource:
    source_id = source.id
    try:
        from app.workers.knowledge_rag_actors import ingest_knowledge_source

        ingest_knowledge_source.send(
            source_id, tenant_id=db.info.get("tenant_id"), user_id=db.info.get("user_id")
        )
    except Exception as exc:
        _logger.exception("knowledge ingest dispatch failed")
        mark_failed(db, source_id, f"Queue dispatch failed: {type(exc).__name__}")
        raise HTTPException(status_code=503, detail="Ingestion queue is unavailable") from exc
    refreshed = db.get(KnowledgeRagSource, source_id)
    return refreshed if refreshed is not None else source


def _require_query_operator(db: Session, request: Request, settings: Settings) -> int:
    """A signed tenant session alone does not grant direct access to raw passages."""
    tenant_id = _require_tenant_id(db)
    user_id = db.info.get("user_id")
    token = settings.knowledge_rag_query_operator_token.get_secret_value()
    ingest = settings.knowledge_rag_ingest_operator_token.get_secret_value()
    supplied = request.headers.get("X-Knowledge-Query-Token", "")
    if (
        not isinstance(user_id, str)
        or not user_id.strip()
        or len(token.strip()) < 32
        or hmac.compare_digest(token.encode(), ingest.encode())
        or not hmac.compare_digest(token.encode(), supplied.encode())
    ):
        raise HTTPException(status_code=403, detail="Consulta técnica reservada a operación")
    return tenant_id


@router.post("/query")
async def query(payload: QueryRequest, request: Request, db: Session = Depends(get_db)) -> dict:
    settings = _enabled()
    tenant_id = _require_query_operator(db, request, settings)
    tenant_info = dict(db.info)
    worker_bind = db.get_bind()
    db.rollback()  # libera la conexion (lookup de tenant de get_db) antes de embeddings/Qdrant
    filters = SearchFilters(
        corpus=payload.corpus,
        authors=tuple(payload.authors),
        languages=tuple(payload.languages),
        doc_types=tuple(d.value for d in payload.doc_types),
        source_ids=tuple(payload.source_ids),
        published_from=payload.published_from,
        published_to=payload.published_to,
        as_of_from=payload.as_of_from,
        as_of_to=payload.as_of_to,
    )

    # Guarda de memoria (A19) ANTES de la traduccion (A20): sin margen en
    # el cgroup la respuesta es 503 y traducir antes quemaba una llamada
    # LLM (cuota) por cada /query en espanol para acabar en el mismo 503.
    try:
        min_dense_score, min_rerank_score, rerank_gate_note = runtime.require_relevance_thresholds(settings)
        runtime.ensure_search_capacity(settings)
    except runtime.KnowledgeSearchUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    # F372: si la pregunta parece espanol se busca tambien con su traduccion
    # al ingles. Sin LLM disponible degrada a solo la original, con nota.
    query_variants: list[str] = []
    translation_notes: list[str] = []
    if settings.knowledge_rag_query_translation:
        variant, note = await query_translation.english_variant(payload.query, settings=settings)
        if variant:
            query_variants.append(variant)
        if note:
            translation_notes.append(note)

    def run():
        try:
            return _run_search()
        finally:
            # En el hilo de busqueda (A20): si el deadline vence, este hilo
            # sigue y marca caliente al terminar de cargar; marcar en el
            # finally de la ruta llegaba antes de que cargaran.
            runtime.mark_models_warm_if_loaded(settings)

    def _run_search():
        with SessionLocal(bind=worker_bind) as worker_db:
            worker_db.info.update(tenant_info)
            return search_knowledge(
                payload.query,
                tenant_id=tenant_id,
                store=runtime.make_store(settings),
                embedder=runtime.make_embedder(settings),
                resolve_parents=parent_resolver(worker_db),
                filters=filters,
                top_k=payload.top_k,
                candidates=settings.knowledge_rag_candidates,
                postprocessors=runtime.make_postprocessors(settings, payload.top_k * 2),
                rrf_k=settings.rag_rrf_k,
                dense_weight=settings.rag_dense_weight,
                sparse_weight=settings.rag_sparse_weight,
                query_variants=query_variants,
                min_dense_score=min_dense_score,
                min_rerank_score=min_rerank_score,
            )

    # Deadline + single-flight compartidos con la pata v2 del chat (A20):
    # /query no tenia ninguno de los dos, asi que N consultas simultaneas
    # apilaban N reranks en el backend (el OOM que #8161 cerro en el chat
    # seguia abierto por esta puerta) y una busqueda en frio ocupaba el
    # hilo sin limite. Al vencer, 503 honesto; el hilo sigue en segundo
    # plano calentando modelos y el reintento entra caliente.
    def run_bounded():
        return runtime.run_search_bounded(
            run,
            timeout_s=float(
                getattr(settings, "knowledge_rag_search_timeout_s", 20.0) or 20.0
            ),
        )

    try:
        result = await run_in_threadpool(run_bounded)
    except runtime.KnowledgeSearchUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        _logger.exception("knowledge query failed")
        raise HTTPException(status_code=503, detail="Knowledge index unavailable") from exc
    notes = [*translation_notes, *result.notes]
    if rerank_gate_note is not None:
        notes.append(rerank_gate_note)
    return {
        "query": result.query,
        "query_variants": result.query_variants,
        "citations": [c.public(include_context=payload.include_context) for c in result.citations],
        "context": result.context if payload.include_context else None,
        "dropped_unverified": result.dropped_unverified,
        "abstain": not result.citations,
        "notes": notes,
    }


def _effective_gates(s) -> dict:
    """Umbrales EFECTIVOS del RAG v2, no solo configurados (A13-H3).

    El valor configurado no dice si el gate está en vigor: el corte denso
    solo aplica si ``min_dense_score > 0`` (``retrieval.py``) y el gate de
    rerank solo si hay modelo de reranker (guarda #7935 en ``/query``).
    La política es la misma que en /query y la frontera unificada.
    """
    min_dense = float(getattr(s, "knowledge_rag_min_dense_score", 0.12))
    min_rerank = getattr(s, "knowledge_rag_min_rerank_score", None)
    reranker = (s.knowledge_rag_reranker_model or "").strip() or None
    dense, rerank, _ = runtime.relevance_thresholds(s)
    dense_active = dense is not None
    rerank_active = rerank is not None
    return {
        "min_dense_score": min_dense,
        "min_rerank_score": min_rerank,
        "reranker": reranker,
        "dense_gate_active": dense_active,
        "dense_gate_reason": (
            "dense cutoff applies: min_dense_score > 0"
            if dense_active
            else "dense cutoff inactive: requires a finite positive min_dense_score"
        ),
        "rerank_gate_active": rerank_active,
        "rerank_gate_reason": (
            "rerank gate applies: reranker model configured"
            if rerank_active
            else (
                "rerank gate inactive: no reranker model configured"
                if reranker is None
                else "rerank gate inactive: requires a finite min_rerank_score"
            )
        ),
    }


def _collection_points(s) -> tuple[int | None, bool, bool | None]:
    """(puntos, Qdrant responde, colección existe) — best-effort (A14).

    Antes «colección no existe» y «Qdrant caído» se fundían en
    ``qdrant_reachable: false``: con el RAG apagado y sin colección creada
    el estado acusaba a Qdrant de caído estando sano. Ahora se pregunta
    primero si la colección existe: ausente -> ``(None, True, False)``;
    sin respuesta -> ``(None, False, None)`` (no se sabe si existe). El
    recuento es aproximado (``exact=False``).
    """
    try:
        store = runtime.make_store(s)
        if not store.client.collection_exists(store.collection):
            return None, True, False
        points = int(store.client.count(collection_name=store.collection, exact=False).count)
    except Exception:  # noqa: BLE001 - /status no puede caer por Qdrant
        _logger.warning("knowledge-rag status: Qdrant no responde", exc_info=True)
        return None, False, None
    return points, True, True


@router.get("/status")
def status() -> dict:
    s = get_settings()
    points, qdrant_reachable, collection_exists = _collection_points(s)
    return {
        "enabled": s.knowledge_rag_enabled,
        "collection": s.knowledge_rag_collection,
        # Umbrales efectivos: sin ellos el estado no dice si la config
        # abstendria siempre (rerank sin modelo) ni si hay corte denso.
        # Es lo que la A10 pidio verificar en el .env de la VM.
        **_effective_gates(s),
        "collection_points": points,
        "qdrant_reachable": qdrant_reachable,
        "collection_exists": collection_exists,
        "child_max_tokens": s.knowledge_rag_child_max_tokens,
        # Capacidad real en este proceso (A20): enabled+gate no basta si la
        # guarda de memoria omite la busqueda aqui.
        **runtime.search_capacity_status(s),
    }


@router.get("/completeness")
def completeness(db: Session = Depends(get_db)) -> dict:
    """CBR-03: completitud del índice v2 del tenant, verificable con sesión.

    /status es público y solo dice flag/gates/puntos: con eso no se puede
    saber si el drenaje de Biblioteca terminó (documentos ready sin fuente
    v2 indexada, o fuentes queued/processing/failed). Aquí, solo para el
    tenant de la sesión: documentos vigentes ready, cuántos tienen
    fragmentos, cuántos tienen fuente v2 indexada (source_uri legacy del
    documento, el mismo que escriben la migración y queue_library_document)
    y el reparto de fuentes por estado. ``complete`` exige que todo
    documento ready con fragmentos esté indexado y que no quede ninguna
    fuente de Biblioteca en cola, en proceso o fallida.
    """
    _enabled()
    tenant_id = _require_tenant_id(db)
    ready_ids = set(db.scalars(select(KnowledgeDocument.id).where(
        KnowledgeDocument.tenant_id == tenant_id,
        KnowledgeDocument.status == "ready",
        KnowledgeDocument.metadata_["upload"]["is_latest"].as_boolean().is_not(False),
    )).all())
    with_chunks = ready_ids & set(db.scalars(
        select(KnowledgeChunk.knowledge_document_id).where(
            KnowledgeChunk.tenant_id == tenant_id,
        ).distinct()
    ).all())
    library_sources = db.execute(
        select(KnowledgeRagSource.source_uri, KnowledgeRagSource.status).where(
            KnowledgeRagSource.tenant_id == tenant_id,
            KnowledgeRagSource.source_uri.like("legacy://knowledge/%"),
        )
    ).all()
    indexed_ids = {
        int(uri.rsplit("/", 1)[-1])
        for uri, status_ in library_sources
        if status_ == "indexed" and uri.rsplit("/", 1)[-1].isdigit()
    }
    pending = sum(1 for _, status_ in library_sources if status_ in {"queued", "processing"})
    failed = sum(1 for _, status_ in library_sources if status_ == "failed")
    by_status = {
        status_: int(count)
        for status_, count in db.execute(
            select(KnowledgeRagSource.status, func.count())
            .where(KnowledgeRagSource.tenant_id == tenant_id)
            .group_by(KnowledgeRagSource.status)
        ).all()
    }
    missing = sorted(with_chunks - indexed_ids)
    return {
        "ready_documents": len(ready_ids),
        "ready_documents_with_chunks": len(with_chunks),
        "ready_documents_without_chunks": len(ready_ids - with_chunks),
        "indexed_library_documents": len(with_chunks & indexed_ids),
        "missing_library_documents": len(missing),
        "missing_document_ids": missing[:50],
        "library_sources_pending": pending,
        "library_sources_failed": failed,
        "sources_by_status": by_status,
        "complete": not missing and pending == 0 and failed == 0,
    }
