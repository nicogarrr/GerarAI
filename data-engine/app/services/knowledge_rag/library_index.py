"""V2 jobs for private Library documents, sourced only from owned SQL chunks."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, replace
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.tenancy import session_tenant_id
from app.models import KnowledgeChunk, KnowledgeDocument
from app.models.knowledge_rag import (
    SOURCE_STATUS_FAILED,
    SOURCE_STATUS_INDEXED,
    SOURCE_STATUS_PROCESSING,
    SOURCE_STATUS_QUEUED,
    KnowledgeRagSource,
)
from app.services.knowledge_rag import runtime
from app.services.knowledge_rag.completeness import STALE_AFTER, library_completeness
from app.services.knowledge_rag.ingest import index_extracted_source, mark_failed, register_source_record
from app.services.knowledge_rag.legacy_migration import (
    LEGACY_SOURCE_PREFIX,
    extracted_from_chunks,
    metadata_for,
)

logger = logging.getLogger(__name__)

# Internally generated marker, not a filename or a client-supplied URI.
# The file registration route only registers supported on-disk extensions.
LIBRARY_SNAPSHOT_MARKER = "db:knowledge-document:"


def _load_snapshot(db: Session, tenant_id: int, document_id: int):
    document = db.scalar(select(KnowledgeDocument).where(
        KnowledgeDocument.id == document_id, KnowledgeDocument.tenant_id == tenant_id,
        KnowledgeDocument.status == "ready",
        KnowledgeDocument.metadata_["upload"]["is_latest"].as_boolean().is_not(False),
    ).with_for_update())
    if document is None:
        raise ValueError("knowledge document not found")
    chunks = db.scalars(select(KnowledgeChunk).where(
        KnowledgeChunk.tenant_id == tenant_id, KnowledgeChunk.knowledge_document_id == document_id,
    ).order_by(KnowledgeChunk.chunk_index)).all()
    meta = replace(metadata_for(document), source_uri=f"{LEGACY_SOURCE_PREFIX}{document_id}", rights="private_use")
    # El digest representa el snapshot canónico, no los bytes del fichero original.
    # La URI incluye el id de copia: un fork y una adopción con texto idéntico
    # deben tener fuentes independientes para poder retirarlas por separado.
    snapshot = json.dumps(
        [asdict(meta), [(c.chunk_index, c.content, c.page_number, c.section_title) for c in chunks]],
        default=str, ensure_ascii=False, separators=(",", ":"), sort_keys=True,
    ).encode("utf-8")
    return meta, document, chunks, sha256(snapshot).hexdigest()


def _is_stale(source: KnowledgeRagSource, now: datetime | None = None) -> bool:
    touched = source.updated_at
    if touched is None:
        return False
    if touched.tzinfo is None:
        touched = touched.replace(tzinfo=UTC)
    return (now or datetime.now(UTC)) - touched > STALE_AFTER


def queue_library_document(db: Session, document_id: int) -> str:
    """Call after committing a document and its chunks; a v2 failure does not undo the copy.

    Devuelve el resultado (los llamadores históricos lo ignoran) para que
    el drenaje sea observable: ``queued``, ``already_queued``,
    ``already_indexed``, ``non_indexable``, ``disabled``, ``no_tenant``,
    ``skipped`` o ``failed``. Idempotente: una fuente fresca en cola o en
    proceso no se duplica; una ``failed``, un ``processing`` abandonado o
    un ``queued`` cuya entrega se perdió (sin tocar en ``STALE_AFTER``)
    sí se reencolan — antes esos dos últimos quedaban pendientes para
    siempre porque solo se reintentaba ``failed``.
    """
    tenant_id = session_tenant_id(db)
    if tenant_id is None:
        return "no_tenant"
    source_id = None
    try:
        if not runtime.get_settings().knowledge_rag_enabled:
            return "disabled"
        meta, _, chunks, digest = _load_snapshot(db, tenant_id, document_id)
        marker = f"{LIBRARY_SNAPSHOT_MARKER}{document_id}"
        result = register_source_record(db, sha256=digest, relative_path=marker, meta=meta, tenant_id=tenant_id)
        source_id = result.source.id
        if not any((chunk.content or "").strip() for chunk in chunks):
            # Sin texto extraíble no hay nada que el worker pueda indexar:
            # se registra el motivo permanente en vez de despachar un
            # trabajo condenado a fallar (o de dejar el documento como
            # «pendiente» sin explicación). La completitud lo clasifica
            # no-indexable y deja de bloquear el aviso de índice parcial.
            if result.source.status != SOURCE_STATUS_INDEXED:
                mark_failed(db, source_id, "ValueError: no extractable text in library document")
            else:
                db.rollback()
            return "non_indexable"
        if not result.created:
            source = result.source
            if source.filename != marker:
                db.rollback()
                return "skipped"
            if source.status == SOURCE_STATUS_INDEXED:
                db.rollback()
                return "already_indexed"
            requeueable = source.status == SOURCE_STATUS_FAILED or (
                source.status in {SOURCE_STATUS_QUEUED, SOURCE_STATUS_PROCESSING}
                and _is_stale(source)
            )
            if not requeueable:
                db.rollback()
                return "already_queued"
            source.status = SOURCE_STATUS_QUEUED
            source.error = None
            db.commit()
        db.rollback()
        from app.workers.knowledge_rag_actors import ingest_knowledge_source

        user_id = db.info.get("user_id")
        ingest_knowledge_source.send(source_id, tenant_id=tenant_id, user_id=user_id if isinstance(user_id, str) else None)
        return "queued"
    except Exception as exc:
        db.rollback()
        if source_id is not None:
            try:
                mark_failed(db, source_id, f"Queue dispatch failed: {type(exc).__name__}")
            except Exception:
                logger.warning("could not record library v2 queue failure for source %s", source_id, exc_info=True)
        logger.warning("library document %s not queued for v2", document_id, exc_info=True)
        return "failed"


# Resultados de ``queue_library_document`` que sacan al documento de la
# lista de accionables (queda encolado, indexado o no-indexable). El
# resto (``failed``, ``skipped``, ``already_queued``) lo deja accionable:
# sin apartarlo, encabezaría el siguiente lote y taparía a los de detrás.
_DRAIN_PROGRESSED = frozenset({"queued", "non_indexable", "already_indexed"})
# Tope del estado que el llamador arrastra entre lotes de una pasada.
_MAX_DRAIN_EXCLUDE = 500


def _sanitize_exclude(exclude_document_ids) -> list[int]:
    seen: list[int] = []
    for value in exclude_document_ids or ():
        if type(value) is int and value > 0 and value not in seen:
            seen.append(value)
        if len(seen) >= _MAX_DRAIN_EXCLUDE:
            break
    return seen


def drain_library_index(
    db: Session, *, limit: int = 25, exclude_document_ids=()
) -> dict[str, Any]:
    """Reencola un lote acotado de documentos accionables del tenant.

    Reanudable e idempotente, y sin bloqueo de cabecera por dos vías:
    la completitud ordena los accionables por último intento (un fallo
    rota al final de la cola) y ``exclude_document_ids`` aparta los que
    ya se intentaron en esta pasada sin progresar (p. ej. ``skipped``,
    cuyo intento no toca ninguna fuente y no rotaría solo). La
    respuesta devuelve ``unprogressed_document_ids`` y
    ``next_exclude_document_ids`` para que el llamador repita la llamada
    hasta ``has_more`` falso, igual que el bucle de backfill legacy de
    la UI; ``actionable_after``/``complete_after`` se miden tras el
    lote, no se deducen de que el lote «se lanzó».
    """
    exclude = _sanitize_exclude(exclude_document_ids)
    empty = {
        "attempted": 0,
        "attempted_document_ids": [],
        "actionable_before": 0,
        "excluded_document_ids": exclude,
        "outcomes": {},
        "progressed_document_ids": [],
        "unprogressed_document_ids": [],
        "next_exclude_document_ids": exclude,
        "actionable_after": 0,
        "complete_after": False,
        "has_more": False,
    }
    tenant_id = session_tenant_id(db)
    if tenant_id is None:
        return {**empty, "error": "no_tenant"}
    if not runtime.get_settings().knowledge_rag_enabled:
        return {**empty, "error": "disabled"}
    before = library_completeness(db, tenant_id)
    actionable = before["actionable_document_ids"]
    excluded = set(exclude)
    candidates = [doc_id for doc_id in actionable if doc_id not in excluded]
    outcomes: dict[str, int] = {}
    progressed: list[int] = []
    unprogressed: list[int] = []
    attempted_ids = candidates[: max(int(limit), 0)]
    for document_id in attempted_ids:
        outcome = queue_library_document(db, document_id)
        outcomes[outcome] = outcomes.get(outcome, 0) + 1
        (progressed if outcome in _DRAIN_PROGRESSED else unprogressed).append(document_id)
    after = library_completeness(db, tenant_id)
    next_exclude = _sanitize_exclude([*exclude, *unprogressed])
    return {
        "attempted": len(attempted_ids),
        "attempted_document_ids": attempted_ids,
        "actionable_before": len(actionable),
        "excluded_document_ids": [doc_id for doc_id in exclude if doc_id in set(actionable)],
        "outcomes": outcomes,
        "progressed_document_ids": progressed,
        "unprogressed_document_ids": unprogressed,
        "next_exclude_document_ids": next_exclude,
        "actionable_after": len(after["actionable_document_ids"]),
        "complete_after": bool(after["complete"]),
        # Queda trabajo que esta pasada aún puede intentar: accionables
        # posteriores que no están apartados en next_exclude.
        "has_more": any(
            doc_id not in set(next_exclude) for doc_id in after["actionable_document_ids"]
        ),
    }


def index_library_document(db: Session, source: KnowledgeRagSource, settings: Settings, **deps: Any) -> dict:
    """Recheck the scoped DB snapshot before entering the common indexing pipeline."""
    tenant_id = session_tenant_id(db)
    if tenant_id is None or source.tenant_id != tenant_id or source.rights != "private_use":
        raise ValueError("knowledge snapshot requires its owner tenant")
    doc_id = int(source.filename.removeprefix(LIBRARY_SNAPSHOT_MARKER))
    if doc_id <= 0 or source.source_uri != f"{LEGACY_SOURCE_PREFIX}{doc_id}":
        raise ValueError("invalid library snapshot provenance")
    source_id = source.id
    meta, document, chunks, digest = _load_snapshot(db, tenant_id, doc_id)
    # La retirada también toma el lock del documento y luego el de la fuente.
    # La carga anterior no debe revivir un objeto ya retirado de la sesión.
    live = db.scalar(select(KnowledgeRagSource).where(
        KnowledgeRagSource.id == source_id, KnowledgeRagSource.tenant_id == tenant_id,
    ).with_for_update().execution_options(populate_existing=True))
    if live is None or live.sha256 != digest:
        raise ValueError("library snapshot was replaced or withdrawn")
    if live.status == SOURCE_STATUS_INDEXED:
        # Entrega duplicada tras terminar la primera (ack perdido, drenaje
        # que reencolo un ``queued`` viejo o doble despacho): el snapshot
        # ya esta indexado con este mismo digest (comprobado arriba), asi
        # que reentrar solo pagaba el escaneo de payloads existentes y la
        # reescritura de padres en la cola knowledge, la que drena a
        # 0,50 CPU/replica. La via de fichero (index_source) ya descartaba
        # ``already_indexed``; la de biblioteca no. Un snapshot distinto
        # no llega aqui: el digest no cuadraria y saldria por el
        # ValueError de arriba, y un documento cambiado registra una
        # fuente nueva por checksum.
        db.rollback()
        return {"status": "skipped", "reason": "already_indexed", "source_id": source_id}
    if live.status == SOURCE_STATUS_PROCESSING and not _is_stale(live):
        # Entrega duplicada (p. ej. el drenaje reencoló un ``queued``
        # viejo que en realidad sí estaba en la cola): otro worker ya
        # reclamó esta fuente y está indexando; entrar también pisaría
        # sus vectores a mitad de lote. Un ``processing`` abandonado sí
        # se reclama aquí abajo.
        db.rollback()
        return {"status": "skipped", "reason": "already_processing", "source_id": source_id}
    extracted = replace(extracted_from_chunks(document, chunks), extractor="library-sql-chunks", warnings=[])
    live.status = SOURCE_STATUS_PROCESSING
    live.error = None
    db.commit()
    return index_extracted_source(
        db, source_id, extracted=extracted, tenant_id=tenant_id, source_sha256=digest, meta=meta,
        store=deps.get("store") or runtime.make_store(settings),
        embedder=deps.get("embedder") or runtime.make_embedder(settings),
        counter=deps.get("counter") or runtime.make_counter(settings.knowledge_rag_dense_model),
        config=deps.get("config") or runtime.chunk_config(settings),
    )
