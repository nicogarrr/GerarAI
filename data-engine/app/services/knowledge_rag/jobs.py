"""Logica del trabajo de ingesta (separada del actor para poder probarla sin broker)."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.knowledge_rag import KnowledgeRagSource
from app.services.knowledge_rag import runtime
from app.services.knowledge_rag.chunking import ChunkingError
from app.services.knowledge_rag.ingest import (
    InboxPathError,
    InsufficientDisk,
    check_disk,
    index_source,
    mark_failed,
    resolve_inbox_path,
)
from app.services.knowledge_rag.internal_exports import registered_file_root
from app.services.knowledge_rag.store import CollectionConfigError

# Errores permanentes: reintentar no cambia nada (flag, disco, ruta, contenido).
PERMANENT = (
    CollectionConfigError,
    runtime.KnowledgeRagDisabled,
    InsufficientDisk,
    InboxPathError,
    ChunkingError,
    ValueError,
)


def run_ingest_job(db: Session, source_id: int, settings: Settings, **deps: Any) -> dict[str, Any]:
    """Ejecuta la ingesta. Todo fallo deja la fuente en ``failed`` con su motivo.

    Permanente -> devuelve ``status: error`` (sin reintento de dramatiq).
    Otro error -> ``failed`` + se relanza para que dramatiq reintente; el
    reintento vuelve a poner ``processing``.
    """
    if db.get(KnowledgeRagSource, source_id) is None:
        db.rollback()
        return {"actor": "ingest_knowledge_source", "status": "error", "error": "source not found"}
    db.rollback()
    try:
        runtime.require_enabled(settings)
        from app.services.knowledge_rag.library_index import LIBRARY_SNAPSHOT_MARKER, index_library_document

        source = db.get(KnowledgeRagSource, source_id)
        if source is None:
            raise InboxPathError("source not found")
        if source.filename.startswith(LIBRARY_SNAPSHOT_MARKER):
            return index_library_document(db, source, settings, **deps)
        filename = source.filename
        root = registered_file_root(settings, source)
        db.rollback()
        check_disk(root, settings.knowledge_rag_min_free_gb)
        path = resolve_inbox_path(root, filename, settings.knowledge_rag_max_file_mb)
        return index_source(
            db,
            source_id,
            path=path,
            store=deps.get("store") or runtime.make_store(settings),
            embedder=deps.get("embedder") or runtime.make_embedder(settings),
            extractor=deps.get("extractor") or runtime.make_extractor(settings),
            counter=deps.get("counter") or runtime.make_counter(settings.knowledge_rag_dense_model),
            config=deps.get("config") or runtime.chunk_config(settings),
        )
    except PERMANENT as exc:
        message = f"{type(exc).__name__}: {exc}"
        mark_failed(db, source_id, message)
        return {"actor": "ingest_knowledge_source", "status": "error", "error": message}
    except Exception as exc:
        mark_failed(db, source_id, f"{type(exc).__name__}: {exc}")
        raise
    except BaseException as exc:
        # TimeLimitExceeded (BaseException, no Exception) en la via de
        # biblioteca: sin marcar failed, la fuente quedaba en ``processing``
        # fresco y el reintento de dramatiq se descartaba como
        # already_processing, dejando el documento parado hasta el lease
        # de 2 h del drenaje (18-dic-2026: 6 fuentes de biblioteca asi,
        # cola knowledge atascada con workers vivos). Marcar failed y
        # relanzar: el reintento reclama al momento y reanuda desde los
        # lotes ya persistidos en Qdrant. La via de fichero ya marca en
        # index_source; re-marcar el mismo motivo es idempotente.
        from dramatiq.middleware.time_limit import TimeLimitExceeded

        if not isinstance(exc, TimeLimitExceeded):
            raise
        mark_failed(db, source_id, f"{type(exc).__name__}: {exc}")
        raise
