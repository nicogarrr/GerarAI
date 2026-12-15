"""Retirada de la fuente canónica y de sus derivados en RAG v2."""

from __future__ import annotations

import logging
from collections.abc import Sequence

from sqlalchemy import ColumnElement, and_, delete, or_, select
from sqlalchemy.orm import Session

from app.core.tenancy import session_tenant_id
from app.models import KnowledgeChunk, KnowledgeDocument
from app.models.knowledge_rag import KnowledgeRagParent, KnowledgeRagSource
from app.services.knowledge_rag.legacy_migration import (
    LEGACY_SOURCE_PREFIX,
    legacy_sha256,
    legacy_source_uri,
)

logger = logging.getLogger(__name__)


def _detach(db: Session, tenant_id: int, condition: ColumnElement[bool]) -> list[int]:
    """Quita fuentes y padres dentro de la misma transacción que la retirada."""
    source_ids = list(db.scalars(
        select(KnowledgeRagSource.id).where(KnowledgeRagSource.tenant_id == tenant_id, condition).with_for_update()
    ))
    if source_ids:
        db.execute(delete(KnowledgeRagParent).where(
            KnowledgeRagParent.tenant_id == tenant_id, KnowledgeRagParent.source_id.in_(source_ids),
        ))
        db.execute(delete(KnowledgeRagSource).where(
            KnowledgeRagSource.tenant_id == tenant_id, KnowledgeRagSource.id.in_(source_ids),
        ))
    return source_ids


def thesis_source_uri(ticker: str, version: int) -> str:
    return f"app://theses/{ticker.upper()}/v{version}"


def detach_thesis(db: Session, *, ticker: str, version: int) -> list[int]:
    tenant_id = session_tenant_id(db)
    if tenant_id is None:
        return []
    return _detach(db, tenant_id, KnowledgeRagSource.source_uri == thesis_source_uri(ticker, version))


def detach_document(db: Session, document: KnowledgeDocument) -> list[int]:
    tenant_id = session_tenant_id(db)
    if tenant_id is None or document.tenant_id != tenant_id:
        return []
    # Serializa la instantánea del worker con el reemplazo/borrado de chunks.
    db.scalar(select(KnowledgeDocument.id).where(
        KnowledgeDocument.id == document.id, KnowledgeDocument.tenant_id == tenant_id,
    ).with_for_update())
    stable_uri = f"{LEGACY_SOURCE_PREFIX}{document.id}"
    conditions = [KnowledgeRagSource.source_uri == stable_uri]
    historical_uri = legacy_source_uri(document)
    if historical_uri != stable_uri:
        # La migración histórica también grababa URLs compartidas por varios
        # documentos. La URL sin checksum no identifica el documento a retirar.
        has_source = db.scalar(select(KnowledgeRagSource.id).where(
            KnowledgeRagSource.tenant_id == tenant_id, KnowledgeRagSource.source_uri == historical_uri,
        ).limit(1))
        if has_source is not None:
            chunks = db.scalars(select(KnowledgeChunk).where(
                KnowledgeChunk.tenant_id == tenant_id, KnowledgeChunk.knowledge_document_id == document.id,
            ).order_by(KnowledgeChunk.chunk_index)).all()
            conditions.append(and_(
                KnowledgeRagSource.source_uri == historical_uri,
                KnowledgeRagSource.sha256 == legacy_sha256(document, chunks),
            ))
    meta = document.metadata_ or {}
    ticker = meta.get("ticker")
    version = meta.get("thesis_version")
    if (
        document.document_type == "own_thesis" and meta.get("auto") == "thesis"
        and isinstance(ticker, str) and ticker and type(version) is int and version > 0
    ):
        conditions.append(KnowledgeRagSource.source_uri == thesis_source_uri(ticker, version))
    return _detach(db, tenant_id, or_(*conditions))


def purge_vectors(tenant_id: int | None, source_ids: Sequence[int]) -> None:
    """Tras commit: si Qdrant falla, ya no hay padres verificables que citar."""
    if tenant_id is None or not source_ids:
        return
    from app.core.config import get_settings
    from app.services.knowledge_rag import runtime

    try:
        store = runtime.make_store(get_settings())
    except Exception:
        logger.warning("v2 vector store unavailable for withdrawn sources %s", list(source_ids), exc_info=True)
        return
    for source_id in source_ids:
        try:
            store.delete_source(tenant_id, source_id)
        except Exception:
            logger.warning("v2 vector purge failed for withdrawn source %s", source_id, exc_info=True)
