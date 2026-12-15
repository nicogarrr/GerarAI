"""Actor Dramatiq de ingesta del RAG de conocimiento.

Modulo propio para no tocar dramatiq_app.py mas
de una linea. Registrado con ``import app.workers.knowledge_rag_actors`` en
dramatiq_app.py: sin ese import el actor se despacha pero nadie lo consume.

Cola dedicada ``knowledge``: Docling es pesado en RAM/CPU y no debe competir con
las colas default/kpis/theses. El worker que la consuma debe arrancarse con
``dramatiq app.workers.dramatiq_app --queues knowledge`` (ver docs/knowledge-rag.md).
"""

from __future__ import annotations

import logging
from typing import Any

import dramatiq

from app.services.knowledge_rag.runtime import INGEST_TIME_LIMIT_MS
from app.workers.dramatiq_app import _handle_actor_error, _session
from app.workers.dramatiq_app import broker as _broker  # noqa: F401

logger = logging.getLogger(__name__)

KNOWLEDGE_QUEUE_NAME = "knowledge"


def _mark_failed_without_session(source_id: int, tenant_id: int | None) -> None:
    """Mark only the queued source owned by the job's tenant."""
    if type(tenant_id) is not int or tenant_id <= 0:
        return
    try:
        from sqlalchemy import update

        from app.core.database import SessionLocal
        from app.models.knowledge_rag import (
            SOURCE_STATUS_FAILED,
            SOURCE_STATUS_QUEUED,
            KnowledgeRagSource,
        )

        with SessionLocal() as db:
            db.execute(
                update(KnowledgeRagSource)
                .where(
                    KnowledgeRagSource.id == source_id,
                    KnowledgeRagSource.tenant_id == tenant_id,
                    KnowledgeRagSource.status == SOURCE_STATUS_QUEUED,
                )
                .values(status=SOURCE_STATUS_FAILED, error="Ingestion session unavailable")
            )
            db.commit()
    except Exception:  # noqa: BLE001 - preserve the original actor error
        logger.warning("Could not record knowledge ingestion session failure [source=%s]", source_id, exc_info=True)


@dramatiq.actor(max_retries=2, min_backoff=60_000, queue_name=KNOWLEDGE_QUEUE_NAME, time_limit=INGEST_TIME_LIMIT_MS)
def ingest_knowledge_source(
    source_id: int,
    *,
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Indexa una fuente ya registrada (checksum ya deduplicado por la API)."""
    from app.core.config import get_settings
    from app.services.knowledge_rag.jobs import run_ingest_job

    # CBR-02: las exportaciones internas despachan con user_id=None (no hay
    # usuario detras); _session lo rechazaba y la fuente quedaba queued para
    # siempre. Principal de servicio acotado al tenant de la fuente.
    try:
        if type(tenant_id) is not int or tenant_id <= 0:
            raise ValueError("A positive tenant ID is required for knowledge ingestion")
        effective_user = user_id or f"service:tenant:{tenant_id}"
        db = _session(tenant_id, effective_user)
    except Exception as exc:
        _mark_failed_without_session(source_id, tenant_id)
        # Un ValueError permanente de sesion no debe reventar crudo: sin esta
        # captura dramatiq lo reintentaba y lo mandaba a dead-letter sin
        # registro estructurado (mismo contrato que refresh_thesis_track_record).
        return _handle_actor_error("ingest_knowledge_source", exc, source_id=source_id)
    try:
        return run_ingest_job(db, source_id, get_settings())
    except Exception as exc:
        # run_ingest_job ya dejo la fuente en failed; transitorio -> dramatiq reintenta.
        return _handle_actor_error("ingest_knowledge_source", exc, source_id=source_id)
    finally:
        db.close()
