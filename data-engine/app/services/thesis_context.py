"""Tenant-scoped retrieved excerpts with PostgreSQL-backed citation identity."""

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Company, Document, DocumentChunk
from app.services.library_context import retrieve_library_context
from app.services.rag import RAGIndex

logger = logging.getLogger(__name__)


def retrieve_thesis_context(db: Session, company: Company, diagnostics: dict | None = None) -> list[dict]:
    """Filas citables y, por separado, incidencias de la recuperación documental."""
    tenant_id = db.info.get("tenant_id")
    if type(tenant_id) is not int or tenant_id <= 0:
        return []
    ticker = (company.ticker or "").strip()
    if not ticker:
        return []
    if diagnostics is None:
        diagnostics = {}
    start = len(diagnostics.get("degraded", []))
    try:
        hits = RAGIndex().search(
            f"{ticker} business risks financial results regulatory filings",
            ticker=ticker, limit=5, tenant_id=tenant_id,
            raise_on_error=True,  # que la caida se distinga de "sin evidencia"
        )
    except Exception as exc:
        # Una caida de Qdrant NO es "sin evidencia": se registra el tipo de
        # la causa (codigo estable, sin texto del downstream) para
        # distinguirla de una busqueda sin resultados.
        logger.warning(
            "RAG legacy de tesis no disponible (%s); contexto solo de biblioteca",
            type(exc).__name__,
        )
        # No se descarta la biblioteca por un fallo al buscar documentos de empresa.
        hits = []
        diagnostics.setdefault("degraded", []).append("company_documents")
    # Hidratacion en lote: una consulta para todos los chunks citados, no
    # una por hit. Los filtros de tenant/empresa son los mismos.
    chunk_ids = []
    for hit in hits:
        if hit.get("entity_type") != "document_chunk":
            continue
        chunk_id = hit.get("entity_id")
        if isinstance(chunk_id, int) and chunk_id not in chunk_ids:
            chunk_ids.append(chunk_id)
    rows = {}
    if chunk_ids:
        rows = {
            chunk.id: (chunk, document)
            for chunk, document in db.execute(
                select(DocumentChunk, Document)
                .join(Document, Document.id == DocumentChunk.document_id)
                .where(
                    DocumentChunk.id.in_(chunk_ids),
                    DocumentChunk.tenant_id == tenant_id,
                    Document.tenant_id == tenant_id,
                    Document.company_id == company.id,
                )
            )
        }
    contexts = []
    seen = set()
    for hit in hits:
        if hit.get("entity_type") != "document_chunk":
            continue
        chunk_id = hit.get("entity_id")
        if not isinstance(chunk_id, int) or chunk_id in seen:
            continue
        row = rows.get(chunk_id)
        if not row:
            continue
        chunk, document = row
        if not chunk.text.strip():
            continue
        seen.add(chunk_id)
        contexts.append({
            "text": chunk.text[:1600], "title": document.title,
            "source_type": document.source_type, "url": document.source_url,
            "document_id": document.id, "chunk_id": chunk.id,
            "chunk_index": chunk.chunk_index,
        })
    query = f"{ticker} investment principles capital allocation business risks"
    library = retrieve_library_context(db, query, diagnostics=diagnostics)
    # La búsqueda de biblioteca puede fallar aunque la de empresa haya respondido.
    # Solo una caída de esta consulta activa SQL, no cero hits ni una abstención v2.
    failures = diagnostics.get("degraded", [])[start:]
    if not library and {"company_documents", "legacy_vector", "unified_retrieval"}.intersection(failures):
        library = retrieve_library_context(db, query, vector=False)
    return contexts + library
