"""La tesis PUBLICADA pasa a ser conocimiento consultable (Biblioteca/RAG).

Decision de producto: aprobar una tesis la da al Cerebro
como conocimiento de forma automatica; rechazarla o publicar una version
nueva retira la anterior. Solo versiones publicadas, con su version y sus
fuentes (el memo Markdown ya las trae); reversible en ambos sentidos.

Los documentos automaticos se marcan en metadata
``{"auto": "thesis", "ticker": ...}`` para localizarlos y sustituirlos sin
tocar jamas documentos subidos por el usuario. Cualquier fallo de ingesta
se loguea y NUNCA rompe la aprobacion: la decision ya esta persistida.
"""

from __future__ import annotations

import logging
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Company, KnowledgeCollection, KnowledgeDocument, ThesisVersion
from app.services.knowledge_library_service import (
    KNOWLEDGE_DOCUMENT_TYPES,
    KnowledgeLibraryService,
    _slug,
)
from app.services.thesis_memo import build_memo_markdown

logger = logging.getLogger("gerarai.thesis_knowledge_sync")

AUTO_FLAG = "thesis"
COLLECTION_NAME = "Tesis publicadas"
DOCUMENT_TYPE = "own_thesis"

# Tipo de ProcessingJob con el que se persisten los intentos fallidos de
# este sync (W-G7): sin el, un fallo solo quedaba en el log y la UI no
# podia listarlo ni reintentarlo. Los exitos no crean fila.
THESIS_KNOWLEDGE_SYNC_JOB_TYPE = "thesis_knowledge_sync"

assert DOCUMENT_TYPE in KNOWLEDGE_DOCUMENT_TYPES


def _auto_documents(db: Session, ticker: str) -> list[KnowledgeDocument]:
    """Documentos auto-generados de tesis de esta empresa (nada manual)."""
    return list(
        db.scalars(
            select(KnowledgeDocument).where(
                KnowledgeDocument.metadata_["auto"].as_string() == AUTO_FLAG,
                KnowledgeDocument.metadata_["ticker"].as_string() == ticker,
            )
        ).all()
    )


def _ensure_collection(db: Session, service: KnowledgeLibraryService) -> KnowledgeCollection:
    slug = _slug(COLLECTION_NAME)
    existing = db.scalar(
        select(KnowledgeCollection).where(KnowledgeCollection.slug == slug)
    )
    if existing is not None:
        return existing
    return service.create_collection(
        db,
        name=COLLECTION_NAME,
        description="Versiones publicadas de las tesis generadas por GerarAI (automatico al aprobar).",
        collection_type="system",
    )


def _mark(document_id: int, db: Session, thesis: ThesisVersion, ticker: str) -> None:
    document = db.get(KnowledgeDocument, document_id)
    if document is None:
        return
    document.metadata_ = {
        **(document.metadata_ or {}),
        "auto": AUTO_FLAG,
        "ticker": ticker,
        "thesis_version_id": thesis.id,
        "thesis_version": thesis.version,
    }
    db.commit()


def _export_thesis_to_rag_v2(
    db: Session,
    company: Company,
    thesis: ThesisVersion,
    markdown: str,
    *,
    settings=None,
    dispatch=None,
) -> dict:
    """Encola la tesis publicada en ``knowledge_rag_v2`` (fail-safe si apagado)."""
    try:
        if settings is None:
            from app.core.config import get_settings

            settings = get_settings()
        if not settings.knowledge_rag_enabled:
            return {"status": "disabled"}

        from app.core.local_date import local_today
        from app.services.knowledge_rag.domain import DocType, SourceMetadata
        from app.services.knowledge_rag.ingest import register_source, resolve_inbox_path

        tenant_id = thesis.tenant_id
        if type(tenant_id) is not int or tenant_id <= 0 or db.info.get("tenant_id") != tenant_id:
            raise ValueError("thesis export requires its own tenant session")
        body = markdown.encode("utf-8")
        if len(body) > settings.knowledge_rag_max_file_mb * 1024 * 1024:
            raise ValueError("thesis export exceeds the inbox file size limit")
        relative = f"theses/t{tenant_id}/v{thesis.version}-{sha256(body).hexdigest()}.md"
        inbox = settings.knowledge_rag_inbox_dir.resolve()
        destination = inbox / relative
        if destination.parent.resolve() != destination.parent:
            raise ValueError("invalid thesis staging directory")
        destination.parent.mkdir(parents=True, exist_ok=True)
        # El worker nunca ve una escritura parcial. Una colisión de nombre solo
        # es posible para los mismos bytes dentro del mismo tenant y versión.
        temporary: Path | None = None
        try:
            with NamedTemporaryFile(dir=destination.parent, delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(body)
            temporary.replace(destination)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        path = resolve_inbox_path(inbox, relative, settings.knowledge_rag_max_file_mb)
        published_date = thesis.updated_at.date() if thesis.updated_at else local_today()
        meta = SourceMetadata(
            title=f"Tesis {company.ticker} v{thesis.version} (publicada)",
            source_uri=f"app://theses/{company.ticker.upper()}/v{thesis.version}",
            language="es",
            doc_type=DocType.MEMO,
            rights="private_use",
            author="GerarAI",
            published_date=published_date,
            ticker=company.ticker,
            entity_kind="thesis",
            is_latest=True,
        )
        reg = register_source(
            db,
            path=path,
            relative_path=relative,
            meta=meta,
            tenant_id=thesis.tenant_id,
        )
        if not reg.created:
            return {"status": "deduplicated", "source_id": reg.source.id}

        source_id = reg.source.id
        if dispatch is None:

            def _default_dispatch(sid: int, *, tenant_id: int | None) -> None:
                from app.workers.knowledge_rag_actors import ingest_knowledge_source

                ingest_knowledge_source.send(sid, tenant_id=tenant_id, user_id=None)

            dispatch_fn = _default_dispatch
        else:
            dispatch_fn = dispatch

        try:
            dispatch_fn(source_id, tenant_id=thesis.tenant_id)
        except Exception:  # noqa: BLE001 - la cola caida no rompe el sync de tesis
            logger.warning("thesis knowledge_rag_v2 dispatch failed", exc_info=True)
            return {"status": "queued", "source_id": source_id, "dispatched": False}
        return {"status": "queued", "source_id": source_id, "dispatched": True}
    except Exception as exc:  # noqa: BLE001 - el sync legacy nunca se rompe por v2
        try:
            db.rollback()
        except Exception:
            pass
        logger.warning(
            "thesis knowledge_rag_v2 export failed for %s v%s: %s",
            company.ticker,
            thesis.version,
            type(exc).__name__,
        )
        return {"status": "failed", "error": type(exc).__name__}


def record_thesis_knowledge_sync_failure(
    db: Session,
    *,
    company: Company,
    thesis: ThesisVersion,
    published: bool,
    result: dict,
) -> None:
    """Persiste un intento fallido para el panel de /knowledge. Nunca lanza.

    Sin esta fila, un fallo de sync solo quedaba en el log: la UI no podia
    listarlo ni reintentarlo. Los exitos no crean fila; un reintento con
    exito marca esta misma fila como completada (no crea otra).
    """
    try:
        from datetime import UTC, datetime

        from app.models import ProcessingJob

        now = datetime.now(UTC)
        db.add(
            ProcessingJob(
                job_type=THESIS_KNOWLEDGE_SYNC_JOB_TYPE,
                entity_type="thesis_version",
                entity_id=thesis.id,
                status="failed",
                result={
                    "ticker": company.ticker,
                    "thesis_version_id": thesis.id,
                    "thesis_version": thesis.version,
                    "published": bool(published),
                    "document_id": result.get("document_id"),
                },
                error=result.get("error") or "sync failed",
                started_at=now,
                completed_at=now,
            )
        )
        db.commit()
    except Exception:
        # La aprobacion ya esta persistida y el sync ya registro su fallo en
        # el log: perder la fila del panel no puede romper nada mas.
        logger.exception(
            "no se pudo persistir el fallo de knowledge sync de la tesis %s",
            thesis.id,
        )
        db.rollback()


def sync_thesis_knowledge(
    db: Session,
    company: Company,
    thesis: ThesisVersion,
    *,
    published: bool,
) -> dict:
    """Mantiene la Biblioteca al dia con la decision de aprobacion.

    ``published=True`` (aprobar): sustituye el documento automatico anterior
    por el memo de ESTA version. ``published=False`` (rechazar): retira el
    documento automatico. Nunca lanza.

    Devuelve el resultado para que la UI pueda contarlo sin inventar:
    ``{"status": "indexed"|"unchanged"|"removed"|"none"|"failed",
       "document_id": int | None, "error": str | None}``. En fallo,
    ``error`` es solo el nombre del tipo de excepcion (sin internos): es
    lo que muestra el panel de sincronizaciones fallidas.
    """
    try:
        return _sync(db, company, thesis, published=published)
    except Exception as exc:
        logger.exception(
            "knowledge sync fallo para la tesis %s (%s)", thesis.id, company.ticker
        )
        return {"status": "failed", "document_id": None, "error": type(exc).__name__}


def _sync(db: Session, company: Company, thesis: ThesisVersion, *, published: bool) -> dict:
    service = KnowledgeLibraryService()
    existing = _auto_documents(db, company.ticker)
    current = next(
        (doc for doc in existing if (doc.metadata_ or {}).get("thesis_version_id") == thesis.id),
        None,
    )
    removed_this_version = False
    for document in existing:
        if published:
            # Aprobar sustituye cualquier version auto-indexada anterior.
            if document is current:
                continue
        elif (document.metadata_ or {}).get("thesis_version_id") != thesis.id:
            # Rechazar solo retira ESTA version: una version publicada mas
            # antigua sigue vigente y conserva su documento.
            continue
        if (document.metadata_ or {}).get("thesis_version_id") == thesis.id:
            removed_this_version = True
        service.delete_document(db, document)
    if not published:
        from app.core.tenancy import session_tenant_id
        from app.services.knowledge_rag.withdrawal import detach_thesis, purge_vectors

        # Puede existir solo en v2, sin una fila legacy que disparase delete_document.
        withdrawn = detach_thesis(db, ticker=company.ticker, version=thesis.version)
        if withdrawn:
            db.commit()
            purge_vectors(session_tenant_id(db), withdrawn)
        # Rechazo: retirado si existia; "none" si no habia nada que retirar.
        return {
            "status": "removed" if removed_this_version or withdrawn else "none",
            "document_id": None,
        }
    if current is not None:
        # Aprobacion de la misma version: idempotente en legacy, pero la
        # exportacion a knowledge_rag_v2 se reintenta siempre. Sin esto, las
        # tesis publicadas antes de encender v2 (Biblioteca legacy llena,
        # v2 con 2 memos) nunca entraban en v2 ni re-aprobando: el backfill
        # era imposible por esta via. register_source deduplica por
        # source_uri+hash, asi que re-exportar lo ya indexado es no-op.
        markdown = build_memo_markdown(db, company, thesis)
        rag_v2 = _export_thesis_to_rag_v2(db, company, thesis, markdown)
        return {"status": "unchanged", "document_id": current.id, "rag_v2": rag_v2}
    collection = _ensure_collection(db, service)
    markdown = build_memo_markdown(db, company, thesis)
    result = service.ingest_bytes(
        db,
        title=f"Tesis {company.ticker} v{thesis.version} (publicada)",
        content=markdown.encode("utf-8"),
        filename=f"tesis-{company.ticker.lower()}-v{thesis.version}.md",
        document_type=DOCUMENT_TYPE,
        collection_id=collection.id,
        author="GerarAI",
        publication_date=thesis.updated_at.date() if thesis.updated_at else None,
        language="es",
        content_type="text/markdown",
        # Columna ticker, no solo metadata: sin ella el documento no aparece
        # en las lecturas de la ficha ni en el filtro por ticker del chat
        # de biblioteca (W-G7); la metadata ya lo llevaba, la columna no.
        ticker=company.ticker,
    )
    document_id = result.get("knowledge_document_id")
    if isinstance(document_id, int):
        _mark(document_id, db, thesis, company.ticker)
    rag_v2 = _export_thesis_to_rag_v2(db, company, thesis, markdown)
    logger.info(
        "tesis %s v%s indexada como conocimiento (doc %s, estado %s)",
        company.ticker, thesis.version, document_id, result.get("status"),
    )
    return {
        "status": "indexed",
        "document_id": document_id if isinstance(document_id, int) else None,
        "rag_v2": rag_v2,
    }
