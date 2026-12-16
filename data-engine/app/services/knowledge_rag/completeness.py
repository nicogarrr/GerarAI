"""Completitud del índice v2 de Biblioteca, por documento y con salida.

CBR-03/04 (continuación de #9952): el primer ``/completeness`` contaba
fuentes, no documentos, y ``complete`` exigía cero fuentes ``failed`` y
cero ``queued``/``processing`` de Biblioteca. Eso no puede apagarse nunca
en una biblioteca real:

- una fuente ``failed`` de una versión anterior del documento (o de un
  documento ya retirado/superado) bloqueaba ``complete`` para siempre,
  aunque la versión vigente estuviera indexada;
- un documento ``ready`` sin texto extraíble (sin fragmentos) no se
  distinguía de uno pendiente: no había motivo ni ids;
- un ``processing`` abandonado (worker muerto) o un ``queued`` cuya
  entrega se perdió contaban como «pendiente» eternamente, sin que nada
  los reencolara: el drenaje se paraba en silencio.

Aquí cada documento vigente ``ready`` se clasifica en un único estado
—``indexed``, ``pending``, ``failed_retryable``, ``missing_source`` o
``non_indexable`` (con motivo)— y ``complete`` solo depende de esos
documentos: todo indexado o no indexable, nada pendiente ni accionable.
Las fuentes que ya no corresponden a un documento vigente se cuentan
aparte (``stale_library_sources``) y las ``failed`` superadas por una
versión indexada también (``superseded_library_sources``); ninguna de
las dos bloquea. ``actionable_document_ids`` es la lista exacta que el
drenaje (``library_index.drain_library_index``) puede reencolar de
forma idempotente: sin fuente, fallidos reintentables y pendientes
abandonados. Va ordenada por último intento (sin fuente primero,
después el intento más antiguo), no por id: con orden por id, los
primeros ``limit`` documentos que fallan siempre encabezaban cada
lote y los de detrás no se intentaban nunca (el mismo bloqueo de
cabecera que el drenaje legacy resolvió con excluidos en la UI).
Un intento que falla actualiza ``updated_at`` de su fuente, así que
rota al final de la cola sin que el llamador guarde estado.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import KnowledgeChunk, KnowledgeDocument
from app.models.knowledge_rag import (
    SOURCE_STATUS_FAILED,
    SOURCE_STATUS_INDEXED,
    SOURCE_STATUS_PROCESSING,
    SOURCE_STATUS_QUEUED,
    KnowledgeRagSource,
)
from app.services.knowledge_rag.legacy_migration import LEGACY_SOURCE_PREFIX

# El actor corta cada entrega a 1 h (runtime.INGEST_TIME_LIMIT_MS); pasado
# el doble sin tocar la fuente, un ``processing`` es un proceso muerto y
# un ``queued`` es una entrega perdida o una cola parada: ambos se pueden
# reencolar sin duplicar trabajo vivo (el reclamo en
# ``index_library_document`` descarta la entrega duplicada).
STALE_AFTER = timedelta(hours=2)

PENDING_STATUSES = frozenset({SOURCE_STATUS_QUEUED, SOURCE_STATUS_PROCESSING})

# Errores permanentes de «no hay texto que indexar»: reintentar el mismo
# snapshot produce el mismo resultado, así que el documento es
# no-indexable con motivo, no un fallo eterno que bloquee ``complete``.
# Los escriben ``ingest.index_prechunked_source`` («no chunks produced»),
# ``legacy_migration.extracted_from_chunks`` («has no text chunks») y
# ``library_index.queue_library_document`` («no extractable text»).
NON_INDEXABLE_ERROR_MARKERS = (
    "no chunks produced",
    "has no text chunks",
    "no extractable text",
)

NO_EXTRACTABLE_TEXT = "no_extractable_text"

# La migración legacy registra ``legacy-{id}.txt`` cuando el documento no
# trae nombre de fichero; su ``source_uri`` puede ser la URL original y no
# ``legacy://knowledge/{id}``, así que sin esto un documento migrado e
# indexado contaba como ausente para siempre.
_LEGACY_FILENAME = re.compile(r"^legacy-(\d+)\.txt$")


@dataclass(frozen=True)
class LibrarySourceState:
    """Estado de una fuente de Biblioteca ya atribuida a un documento."""

    document_id: int | None
    status: str
    error: str | None = None
    updated_at: datetime | None = None


def document_id_for_source(source_uri: str, filename: str) -> int | None:
    """Documento legacy de una fuente, por URI canónica o nombre de migración."""
    if source_uri.startswith(LEGACY_SOURCE_PREFIX):
        tail = source_uri.removeprefix(LEGACY_SOURCE_PREFIX)
        return int(tail) if tail.isdigit() else None
    match = _LEGACY_FILENAME.match(filename or "")
    return int(match.group(1)) if match else None


def _touched(updated_at: datetime | None) -> datetime | None:
    if updated_at is None:
        return None
    return updated_at if updated_at.tzinfo is not None else updated_at.replace(tzinfo=UTC)


def _is_stale(updated_at: datetime | None, now: datetime) -> bool:
    touched = _touched(updated_at)
    return touched is not None and now - touched > STALE_AFTER


def _last_attempt(sources: list[LibrarySourceState]) -> datetime | None:
    """Último toque de las fuentes del documento; ``None`` si no consta."""
    touched = [t for t in (_touched(s.updated_at) for s in sources) if t is not None]
    return max(touched) if touched else None


def _non_indexable_reason(error: str | None) -> str | None:
    text = (error or "").lower()
    if any(marker in text for marker in NON_INDEXABLE_ERROR_MARKERS):
        return NO_EXTRACTABLE_TEXT
    return None


def classify_library_completeness(
    *,
    ready_ids: set[int],
    with_chunks_ids: set[int],
    sources: list[LibrarySourceState],
    now: datetime | None = None,
) -> dict[str, Any]:
    """Clasifica cada documento vigente; función pura, sin BD.

    Precedencia por documento: pendiente fresco (hay una versión en
    vuelo, la indexada puede ser anterior) > indexado > no-indexable
    sin fragmentos > no-indexable por error permanente > pendiente
    abandonado > fallido reintentable > sin fuente. Un pendiente
    abandonado solo bloquea si es la única vía del documento: si ya hay
    una versión indexada, un pendiente fresco o un motivo no-indexable,
    el abandonado es de un snapshot superado cuya entrega se perdió y
    nadie va a ejecutar; contarlo como pendiente bloquearía
    ``complete`` para siempre aunque el drenaje reencole el vigente.
    """
    moment = now or datetime.now(UTC)
    with_chunks = ready_ids & with_chunks_ids
    by_document: dict[int, list[LibrarySourceState]] = defaultdict(list)
    stale_sources = 0
    for source in sources:
        if source.document_id is None or source.document_id not in ready_ids:
            stale_sources += 1
        else:
            by_document[source.document_id].append(source)

    indexed: list[int] = []
    pending: list[int] = []
    abandoned: list[int] = []
    failed_retryable: list[int] = []
    missing_source: list[int] = []
    non_indexable: list[int] = []
    non_indexable_reasons: dict[int, str] = {}
    superseded_sources = 0
    pending_sources = 0
    failed_sources = 0
    # Último intento por documento accionable, para ordenar el drenaje
    # por antigüedad del intento y no por id (ver docstring del módulo).
    actionable_attempt: dict[int, datetime | None] = {}

    for document_id in sorted(ready_ids):
        doc_sources = by_document.get(document_id, [])
        pending_doc = [s for s in doc_sources if s.status in PENDING_STATUSES]
        fresh_pending = [s for s in pending_doc if not _is_stale(s.updated_at, moment)]
        stale_pending = [s for s in pending_doc if _is_stale(s.updated_at, moment)]
        indexed_doc = [s for s in doc_sources if s.status == SOURCE_STATUS_INDEXED]
        failed_doc = [s for s in doc_sources if s.status == SOURCE_STATUS_FAILED]
        if fresh_pending:
            pending.append(document_id)
            pending_sources += len(fresh_pending)
            failed_sources += len(failed_doc)
            superseded_sources += len(stale_pending)
        elif indexed_doc:
            indexed.append(document_id)
            # Fallos y pendientes abandonados de snapshots anteriores ya
            # superados por la versión indexada: se cuentan, pero no
            # bloquean ``complete``.
            superseded_sources += len(failed_doc) + len(stale_pending)
        elif document_id not in with_chunks:
            non_indexable.append(document_id)
            non_indexable_reasons[document_id] = NO_EXTRACTABLE_TEXT
            superseded_sources += len(failed_doc) + len(stale_pending)
        elif failed_doc and all(_non_indexable_reason(s.error) for s in failed_doc):
            non_indexable.append(document_id)
            non_indexable_reasons[document_id] = NO_EXTRACTABLE_TEXT
            superseded_sources += len(stale_pending)
        elif stale_pending:
            pending.append(document_id)
            abandoned.append(document_id)
            actionable_attempt[document_id] = _last_attempt(stale_pending)
            pending_sources += len(stale_pending)
            failed_sources += len(failed_doc)
        elif failed_doc:
            failed_retryable.append(document_id)
            actionable_attempt[document_id] = _last_attempt(failed_doc)
            failed_sources += len(failed_doc)
        elif doc_sources:
            # Estado desconocido: no es indexado ni pendiente conocido;
            # se trata como reintentable para que el drenaje lo toque y
            # el estado real quede registrado, no como completo.
            failed_retryable.append(document_id)
            actionable_attempt[document_id] = _last_attempt(doc_sources)
        else:
            missing_source.append(document_id)
            actionable_attempt[document_id] = None

    # Compatibilidad con #9952: «missing» = con fragmentos y sin fuente
    # indexada, sea cual sea el motivo (en cola, fallido o sin fuente).
    indexed_set = set(indexed)
    missing = sorted(with_chunks - indexed_set)
    # Sin fuente (nunca intentado) primero; después, intento más
    # antiguo primero. Un documento que acaba de fallar rota detrás de
    # los que llevan más tiempo esperando, así que repetir el drenaje
    # recorre toda la cola aunque la cabecera falle siempre.
    actionable = sorted(
        actionable_attempt,
        key=lambda doc_id: (
            actionable_attempt[doc_id] is not None,
            actionable_attempt[doc_id] or datetime.min.replace(tzinfo=UTC),
            doc_id,
        ),
    )
    return {
        "ready_documents": len(ready_ids),
        "ready_documents_with_chunks": len(with_chunks),
        "ready_documents_without_chunks": len(ready_ids - with_chunks),
        "indexed_library_documents": len(indexed),
        "missing_library_documents": len(missing),
        "missing_document_ids": missing,
        "library_sources_pending": pending_sources,
        "library_sources_failed": failed_sources,
        # Reparto por documento vigente: indexado / pendiente /
        # no-indexable es lo que permite apagar el aviso de búsqueda
        # parcial cuando el drenaje termina de verdad.
        "documents_indexed": len(indexed),
        "documents_pending": len(pending),
        "documents_failed_retryable": len(failed_retryable),
        "documents_missing_source": len(missing_source),
        "documents_non_indexable": len(non_indexable),
        "indexed_document_ids": indexed,
        "pending_document_ids": pending,
        "abandoned_document_ids": abandoned,
        "failed_document_ids": failed_retryable,
        "missing_source_document_ids": missing_source,
        "non_indexable_document_ids": non_indexable,
        "non_indexable_reasons": non_indexable_reasons,
        "actionable_document_ids": actionable,
        "stale_library_sources": stale_sources,
        "superseded_library_sources": superseded_sources,
        "complete": not pending and not failed_retryable and not missing_source,
    }


def library_completeness(
    db: Session, tenant_id: int, *, now: datetime | None = None
) -> dict[str, Any]:
    """Completitud del tenant con sesión: conteos verificables, sin tocar nada."""
    ready_ids = set(db.scalars(select(KnowledgeDocument.id).where(
        KnowledgeDocument.tenant_id == tenant_id,
        KnowledgeDocument.status == "ready",
        KnowledgeDocument.metadata_["upload"]["is_latest"].as_boolean().is_not(False),
    )).all())
    with_chunks_ids = set(db.scalars(
        select(KnowledgeChunk.knowledge_document_id).where(
            KnowledgeChunk.tenant_id == tenant_id,
        ).distinct()
    ).all())
    rows = db.execute(
        select(
            KnowledgeRagSource.source_uri,
            KnowledgeRagSource.filename,
            KnowledgeRagSource.status,
            KnowledgeRagSource.error,
            KnowledgeRagSource.updated_at,
        ).where(
            KnowledgeRagSource.tenant_id == tenant_id,
            or_(
                KnowledgeRagSource.source_uri.like(f"{LEGACY_SOURCE_PREFIX}%"),
                KnowledgeRagSource.filename.like("legacy-%.txt"),
            ),
        )
    ).all()
    sources = [
        LibrarySourceState(
            document_id=document_id_for_source(uri, filename),
            status=status,
            error=error,
            updated_at=updated_at,
        )
        for uri, filename, status, error, updated_at in rows
    ]
    result = classify_library_completeness(
        ready_ids=ready_ids, with_chunks_ids=with_chunks_ids, sources=sources, now=now,
    )
    result["sources_by_status"] = {
        status: int(count)
        for status, count in db.execute(
            select(KnowledgeRagSource.status, func.count())
            .where(KnowledgeRagSource.tenant_id == tenant_id)
            .group_by(KnowledgeRagSource.status)
        ).all()
    }
    return result


def public_completeness(result: dict[str, Any], *, id_limit: int = 50) -> dict[str, Any]:
    """Vista para la API: ids acotados, conteos completos."""
    public = dict(result)
    for key, value in list(public.items()):
        if key.endswith("_document_ids") and isinstance(value, list):
            public[key] = value[:id_limit]
    reasons = public.get("non_indexable_reasons") or {}
    public["non_indexable_reasons"] = {
        str(document_id): reason
        for document_id, reason in list(reasons.items())[:id_limit]
    }
    return public
