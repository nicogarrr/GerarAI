"""V2 jobs for private Library documents, sourced only from owned SQL chunks."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, replace
from hashlib import sha256
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.tenancy import session_tenant_id
from app.models import KnowledgeChunk, KnowledgeDocument
from app.models.knowledge_rag import (
    SOURCE_STATUS_FAILED,
    SOURCE_STATUS_PROCESSING,
    SOURCE_STATUS_QUEUED,
    KnowledgeRagSource,
)
from app.services.knowledge_rag import runtime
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


def queue_library_document(db: Session, document_id: int) -> None:
    """Call after committing a document and its chunks; a v2 failure does not undo the copy."""
    tenant_id = session_tenant_id(db)
    if tenant_id is None:
        return
    source_id = None
    try:
        if not runtime.get_settings().knowledge_rag_enabled:
            return
        meta, _, _, digest = _load_snapshot(db, tenant_id, document_id)
        marker = f"{LIBRARY_SNAPSHOT_MARKER}{document_id}"
        result = register_source_record(db, sha256=digest, relative_path=marker, meta=meta, tenant_id=tenant_id)
        if not result.created:
            if result.source.filename != marker or result.source.status != SOURCE_STATUS_FAILED:
                db.rollback()
                return
            result.source.status = SOURCE_STATUS_QUEUED
            result.source.error = None
            db.commit()
        source_id = result.source.id
        db.rollback()
        from app.workers.knowledge_rag_actors import ingest_knowledge_source

        user_id = db.info.get("user_id")
        ingest_knowledge_source.send(source_id, tenant_id=tenant_id, user_id=user_id if isinstance(user_id, str) else None)
    except Exception as exc:
        db.rollback()
        if source_id is not None:
            try:
                mark_failed(db, source_id, f"Queue dispatch failed: {type(exc).__name__}")
            except Exception:
                logger.warning("could not record library v2 queue failure for source %s", source_id, exc_info=True)
        logger.warning("library document %s not queued for v2", document_id, exc_info=True)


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
