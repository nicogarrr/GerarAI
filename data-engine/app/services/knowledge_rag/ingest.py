"""Ingesta: fuente -> checksum/dedupe -> extraccion -> chunks -> vectores -> Qdrant."""

from __future__ import annotations

import hashlib
import logging
import shutil
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import delete, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.knowledge_rag import (
    SOURCE_STATUS_FAILED,
    SOURCE_STATUS_INDEXED,
    SOURCE_STATUS_PROCESSING,
    SOURCE_STATUS_QUEUED,
    KnowledgeRagParent,
    KnowledgeRagSource,
)
from app.services.knowledge_rag.chunking import ChunkConfig, chunk_document
from app.services.knowledge_rag.domain import (
    ChildChunk,
    DocType,
    ExtractedDocument,
    ParentChunk,
    SourceMetadata,
    payload_for_child,
)
from app.services.knowledge_rag.embedding import Embedder
from app.services.knowledge_rag.extract import SUPPORTED_EXTENSIONS
from app.services.knowledge_rag.store import KnowledgeStore
from app.services.knowledge_rag.tokens import TokenCounter

logger = logging.getLogger(__name__)

# Lote de embeddings por upsert a Qdrant. 5 -> 16 (16-dic-2026, drenaje de
# biblioteca): es el mismo lote que ya usa la migracion legacy
# (legacy_migration.embed_batch=16) con este embedder y este store, y con el
# techo CPU del worker en 1,50 el lote de 5 dejaba la inferencia ONNX por
# debajo del techo (uso medido ~1,2 CPU) pagando ademas sparse + PUT
# wait=true + sonda de vida por cada 5 hijos. Hijos de <=200 tokens: las
# activaciones extra caben en el margen medido del worker (anon 2,09 GiB de
# 4 GiB, oom=0). El techo de embed_dense (_EMBED_MAX_BATCH=32) sigue por
# encima, asi que la puerta de consultas no cambia de comportamiento.
EMBED_BATCH = 16

Extractor = Callable[[Path], ExtractedDocument]


class InsufficientDisk(RuntimeError):
    """El VM va justo de disco: la ingesta se niega antes de empezar."""


class InboxPathError(ValueError):
    pass


def check_disk(path: Path, min_free_gb: float) -> None:
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    free_gb = shutil.disk_usage(probe).free / 1e9
    if free_gb < min_free_gb:
        raise InsufficientDisk(f"only {free_gb:.1f} GB free (< {min_free_gb} GB): ingestion refused")


def resolve_inbox_path(inbox: Path, relative: str, max_mb: int) -> Path:
    """Solo ficheros dentro del inbox; sin absolutos ni '..' ni symlinks fuera."""
    if not relative or Path(relative).is_absolute():
        raise InboxPathError("path must be relative to the knowledge inbox")
    root = inbox.resolve()
    target = (root / relative).resolve()
    if root != target and root not in target.parents:
        raise InboxPathError("path escapes the knowledge inbox")
    if not target.is_file():
        raise InboxPathError("file not found in the knowledge inbox")
    if target.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise InboxPathError(f"unsupported file type {target.suffix!r}")
    if target.stat().st_size > max_mb * 1024 * 1024:
        raise InboxPathError(f"file larger than {max_mb} MB")
    return target


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


@dataclass
class RegisterResult:
    source: KnowledgeRagSource
    created: bool  # False = duplicado por checksum


def register_source(
    db: Session,
    *,
    path: Path,
    relative_path: str,
    meta: SourceMetadata,
    tenant_id: int | None,
) -> RegisterResult:
    return register_source_record(
        db,
        sha256=file_sha256(path),
        relative_path=relative_path,
        meta=meta,
        tenant_id=tenant_id,
    )


def register_source_record(
    db: Session,
    *,
    sha256: str,
    relative_path: str,
    meta: SourceMetadata,
    tenant_id: int | None,
) -> RegisterResult:
    """Registra una fuente ya hasheada (migraciones o ingesta sin fichero)."""
    meta.validate()
    existing = db.scalar(
        select(KnowledgeRagSource).where(
            KnowledgeRagSource.sha256 == sha256, KnowledgeRagSource.tenant_id == tenant_id
        )
    )
    if existing is not None:
        return RegisterResult(existing, False)
    source = KnowledgeRagSource(
        tenant_id=tenant_id,
        sha256=sha256,
        title=meta.title,
        author=meta.author,
        source_uri=meta.source_uri,
        filename=relative_path,
        published_date=meta.published_date,
        as_of=meta.as_of,
        language=meta.language,
        doc_type=meta.doc_type.value,
        corpus=meta.corpus.value,
        rights=meta.rights,
        status=SOURCE_STATUS_QUEUED,
        warnings=[],
    )
    db.add(source)
    try:
        db.commit()
    except IntegrityError:
        # Subida concurrente del mismo fichero: la otra transaccion gano el unique
        # (tenant, sha256). Es un duplicado, no un error.
        db.rollback()
        winner = db.scalar(
            select(KnowledgeRagSource).where(
                KnowledgeRagSource.sha256 == sha256, KnowledgeRagSource.tenant_id == tenant_id
            )
        )
        if winner is None:
            raise
        return RegisterResult(winner, False)
    db.refresh(source)
    return RegisterResult(source, True)


def metadata_from_source(source: KnowledgeRagSource) -> SourceMetadata:
    return SourceMetadata(
        title=source.title,
        source_uri=source.source_uri,
        language=source.language,
        doc_type=DocType(source.doc_type),
        rights=source.rights,
        author=source.author,
        published_date=source.published_date,
        as_of=source.as_of,
    ).validate()


def _thesis_source_version(source_uri: str) -> tuple[str, int] | None:
    """(ticker, version) si la fuente es una tesis exportada (``app://theses/<TICKER>/v<N>``)."""
    rest = source_uri.removeprefix("app://theses/")
    if rest == source_uri:
        return None
    ticker, sep, version = rest.rpartition("/v")
    if not sep or not ticker or not version.isdigit():
        return None
    return ticker.upper(), int(version)


def mark_failed(db: Session, source_id: int, message: str) -> None:
    """Estado terminal ``failed`` con motivo (nunca se deja 'queued' eterno)."""
    db.rollback()
    source = db.get(KnowledgeRagSource, source_id)
    if source is not None:
        source.status = SOURCE_STATUS_FAILED
        # source.error sale tal cual en la API de fuentes: los llamadores pasan
        # f"{type(exc).__name__}: {exc}" y eso puede llevar una URL con key.
        from app.core.errors import redact_secrets

        source.error = redact_secrets(message)[:2000]
        db.commit()
    db.rollback()


# Lease del reclamo de ingesta: el actor corta cada entrega a 1 h
# (runtime.INGEST_TIME_LIMIT_MS), asi que un ``processing`` tocado hace mas
# del doble es un proceso muerto (SIGKILL/OOM), no trabajo vivo. Mismo
# umbral que completeness.STALE_AFTER y routes._processing_abandoned.
CLAIM_LEASE = timedelta(hours=2)

CLAIM_CLAIMED = "claimed"
CLAIM_ALREADY_INDEXED = "already_indexed"
CLAIM_ALREADY_PROCESSING = "already_processing"
CLAIM_NOT_FOUND = "not_found"


def claim_source(
    db: Session,
    source_id: int,
    *,
    tenant_id: int | None,
    now: datetime | None = None,
) -> str:
    """Reclama una fuente para indexarla con UN UPDATE condicional atomico.

    Antes ``index_source`` leia el estado y ponia ``processing`` sin
    condicion: con 2 replicas de worker-knowledge, una entrega duplicada
    del mismo mensaje (reencolado por drenaje, reintento de dramatiq tras
    perder el ack, doble despacho) entraba en ambas y las dos hacian
    DELETE/PUT en Qdrant sobre la misma fuente en los mismos segundos,
    quemando la CPU que la ingesta ya satura. La via de biblioteca ya se
    protegia con ``FOR UPDATE`` + chequeo de estado; la de fichero no.

    El UPDATE solo gana si la fuente esta ``queued``/``failed`` (reintento
    legitimo) o ``processing`` con el lease vencido (proceso muerto). En
    Postgres el segundo UPDATE espera el lock de fila del primero y
    reevalua el WHERE ya con ``processing`` fresco: rowcount 0, sin tocar
    nada. Devuelve ``claimed`` o el motivo de descarte; el perdedor NO
    debe marcar ``failed`` (pisaria al ganador).
    """
    moment = now or datetime.now(UTC)
    result = db.execute(
        update(KnowledgeRagSource)
        .where(
            KnowledgeRagSource.id == source_id,
            KnowledgeRagSource.tenant_id == tenant_id,
            or_(
                KnowledgeRagSource.status.in_((SOURCE_STATUS_QUEUED, SOURCE_STATUS_FAILED)),
                (
                    (KnowledgeRagSource.status == SOURCE_STATUS_PROCESSING)
                    & (KnowledgeRagSource.updated_at < moment - CLAIM_LEASE)
                ),
            ),
        )
        .values(status=SOURCE_STATUS_PROCESSING, error=None, updated_at=moment)
        .execution_options(synchronize_session=False)
    )
    db.commit()
    db.rollback()  # libera la conexion antes del trabajo pesado (fase B)
    if result.rowcount == 1:
        return CLAIM_CLAIMED
    status = db.scalar(
        select(KnowledgeRagSource.status).where(
            KnowledgeRagSource.id == source_id,
            KnowledgeRagSource.tenant_id == tenant_id,
        )
    )
    db.rollback()
    if status is None:
        return CLAIM_NOT_FOUND
    if status == SOURCE_STATUS_INDEXED:
        return CLAIM_ALREADY_INDEXED
    return CLAIM_ALREADY_PROCESSING


def index_source(
    db: Session,
    source_id: int,
    *,
    path: Path,
    store: KnowledgeStore,
    embedder: Embedder,
    extractor: Extractor,
    counter: TokenCounter,
    config: ChunkConfig,
) -> dict[str, Any]:
    """Reindexa una fuente registrada. Idempotente: limpia lo parcial antes.

    Tres fases para NO retener una conexion de BD durante Docling, embeddings ni
    Qdrant (pool pequeno): (A) transaccion corta que lee la fuente y la marca
    ``processing``; (B) trabajo pesado SIN sesion abierta, solo con valores
    planos; (C) transaccion corta que guarda padres y marca ``indexed``.
    """
    from dramatiq.middleware.time_limit import TimeLimitExceeded

    source = db.get(KnowledgeRagSource, source_id)
    if source is None:
        raise LookupError(f"knowledge source {source_id} not found")
    if source.status == SOURCE_STATUS_INDEXED:
        db.rollback()
        return {"status": "skipped", "reason": "already_indexed", "source_id": source_id}
    meta = metadata_from_source(source)
    tenant_id, sha256 = source.tenant_id, source.sha256
    superseded_source_ids: list[int] = []
    thesis_family = _thesis_source_version(source.source_uri)
    if thesis_family is not None:
        # La exportacion de tesis no persiste ticker/entity_kind/is_latest en el
        # registro (no hay columnas): se recomputan aqui desde source_uri para que
        # el payload los lleve de verdad, y la version nueva retira el "latest"
        # de las anteriores del mismo documento y tenant.
        ticker, version = thesis_family
        siblings = db.scalars(
            select(KnowledgeRagSource).where(
                KnowledgeRagSource.tenant_id == tenant_id,
                KnowledgeRagSource.source_uri.like(f"app://theses/{ticker}/v%"),
                KnowledgeRagSource.id != source_id,
            )
        ).all()
        sibling_versions = {
            s.id: found[1] for s in siblings if (found := _thesis_source_version(s.source_uri)) is not None
        }
        meta = replace(
            meta,
            ticker=ticker,
            entity_kind="thesis",
            is_latest=not any(v > version for v in sibling_versions.values()),
        )
        superseded_source_ids = [sid for sid, v in sibling_versions.items() if v < version]
    # Reclamo atomico entre replicas: si otra entrega ya esta indexando
    # esta fuente, esta se descarta sin extraer, sin tocar Qdrant y sin
    # marcar failed (el ganador sigue vivo). Ver claim_source.
    db.rollback()  # cierra la lectura; el UPDATE condicional decide
    claim = claim_source(db, source_id, tenant_id=tenant_id)
    if claim != CLAIM_CLAIMED:
        if claim == CLAIM_NOT_FOUND:
            raise LookupError(f"knowledge source {source_id} not found")
        return {"status": "skipped", "reason": claim, "source_id": source_id}
    try:
        # --- Fase B: sin conexion de BD ---
        if file_sha256(path) != sha256:
            raise ValueError("file content no longer matches the registered sha256")
        extracted = extractor(path)
        return index_extracted_source(
            db,
            source_id,
            extracted=extracted,
            tenant_id=tenant_id,
            source_sha256=sha256,
            meta=meta,
            store=store,
            embedder=embedder,
            counter=counter,
            config=config,
            superseded_source_ids=superseded_source_ids,
        )
    except (Exception, TimeLimitExceeded) as exc:
        # TimeLimitExceeded es BaseException: sin listarlo la fuente quedaba en
        # ``processing`` sin error ni salida (ni la API ni el actor la
        # recuperaban). Se marca failed y se relanza para el reintento.
        mark_failed(db, source_id, f"{type(exc).__name__}: {exc}")
        raise


def index_extracted_source(
    db: Session,
    source_id: int,
    *,
    extracted: ExtractedDocument,
    tenant_id: int | None,
    source_sha256: str,
    meta: SourceMetadata,
    store: KnowledgeStore,
    embedder: Embedder,
    counter: TokenCounter,
    config: ChunkConfig,
    superseded_source_ids: Sequence[int] = (),
    embed_batch: int = EMBED_BATCH,
) -> dict[str, Any]:
    """Trocea, embebe y guarda un documento YA extraido (fases B y C).

    ``index_source`` lo usa tras extraer el fichero; la migracion legacy lo usa
    con un ``ExtractedDocument`` construido desde ``knowledge_chunks``. El
    llamador deja la fuente en ``processing`` y marca ``failed`` si esto lanza.
    """
    db.rollback()  # sin transaccion abierta durante embeddings ni Qdrant
    parents, children = chunk_document(
        extracted,
        title=meta.title,
        source_sha256=source_sha256,
        count=counter,
        config=config,
        id_namespace=f"{tenant_id if tenant_id is not None else 'none'}:{source_id}:{source_sha256}",
    )
    return index_prechunked_source(
        db, source_id, tenant_id=tenant_id, source_sha256=source_sha256, meta=meta,
        parents=parents, children=children, extractor=extracted.extractor, warnings=extracted.warnings,
        store=store, embedder=embedder, superseded_source_ids=superseded_source_ids, embed_batch=embed_batch,
    )


def _payload_matches(existing: dict[str, Any] | None, expected: dict[str, Any]) -> bool:
    """True si el punto ya persistido es exactamente el de esta version.

    Qdrant puede omitir claves con valor None al devolver el payload, asi
    que un None esperado casa con clave ausente; cualquier otra diferencia
    (otro sha, otro texto, metadatos nuevos) obliga a re-embeber ese hijo.
    """
    if not existing:
        return False
    return all(existing.get(key) == value for key, value in expected.items())


def index_prechunked_source(
    db: Session,
    source_id: int,
    *,
    tenant_id: int | None,
    source_sha256: str,
    meta: SourceMetadata,
    parents: Sequence[ParentChunk],
    children: Sequence[ChildChunk],
    extractor: str,
    warnings: Sequence[str],
    store: KnowledgeStore,
    embedder: Embedder,
    superseded_source_ids: Sequence[int] = (),
    embed_batch: int = EMBED_BATCH,
) -> dict[str, Any]:
    """Persiste lotes v2; la retirada SQL invalida todo lote en vuelo.

    Reanudable (18-dic-2026, cola knowledge atascada en prod): los ids de
    hijo son deterministas, asi que un reintento salta los lotes cuyo punto
    ya esta en Qdrant con el payload exacto de esta version y solo embebe
    los que faltan; los puntos de versiones anteriores se podan al final
    (``prune_source``), no al principio. Antes cada intento empezaba con
    ``delete_source`` + re-embed completo: un libro de ~1.000 hijos a
    0,50 CPU/replica tarda mas que el TimeLimit de 1 h del actor, el
    reintento borraba el progreso y la fuente no terminaba nunca
    (livelock: cabeza ready de 5 h, profundidad constante, readiness
    ``queues:queue_stuck`` con los workers vivos y trabajando).
    """
    if not children:
        raise ValueError("no chunks produced from the document")
    scope = (KnowledgeRagSource.id == source_id, KnowledgeRagSource.tenant_id == tenant_id)

    def source_is_live() -> bool:
        try:
            return db.scalar(select(KnowledgeRagSource.id).where(*scope)) is not None
        finally:
            db.rollback()  # No reservar una conexión durante embeddings o upsert.

    def require_live() -> None:
        if not source_is_live():
            raise LookupError(f"knowledge source {source_id} disappeared")

    def heartbeat() -> None:
        # ``updated_at`` es el lease del reclamo (CLAIM_LEASE/STALE_AFTER,
        # 2 h): sin tocarlo por lote, una ingesta larga viva parece muerta
        # y el drenaje reencola un duplicado que compite por la misma
        # fuente. Un UPDATE corto por lote no retiene conexion entre lotes.
        try:
            db.execute(
                update(KnowledgeRagSource)
                .where(*scope, KnowledgeRagSource.status == SOURCE_STATUS_PROCESSING)
                .values(updated_at=datetime.now(UTC))
                .execution_options(synchronize_session=False)
            )
            db.commit()
        finally:
            db.rollback()

    resumed = 0
    embedded = 0
    try:
        require_live()
        store.ensure_collection()
        by_id = {p.id: p for p in parents}
        payloads = {
            c.id: payload_for_child(
                c, by_id[c.parent_id], meta, tenant_id=tenant_id,
                source_id=source_id, source_sha256=source_sha256, extractor=extractor,
            )
            for c in children
        }
        existing: dict[str, dict[str, Any]] = {}
        existing_payloads = getattr(store, "existing_payloads", None)
        if callable(existing_payloads):
            existing = existing_payloads([c.id for c in children])
        else:  # store sin checkpoint (dobles antiguos): comportamiento previo
            store.delete_source(tenant_id, source_id)
        pending = [
            c for c in children
            if not _payload_matches(existing.get(c.id), payloads[c.id])
        ]
        resumed = len(children) - len(pending)
        batch_size = max(int(embed_batch), 1)
        for start in range(0, len(pending), batch_size):
            batch = pending[start : start + batch_size]
            texts = [c.embed_text for c in batch]
            dense = embedder.dense_docs(texts, batch_size=batch_size)
            sparse = embedder.sparse_docs(texts)
            require_live()
            store.upsert(
                [c.id for c in batch], dense, sparse,
                [payloads[c.id] for c in batch],
            )
            embedded += len(batch)
            heartbeat()
        prune_source = getattr(store, "prune_source", None)
        if callable(prune_source):
            require_live()
            prune_source(tenant_id, source_id, {c.id for c in children})
        # Tomamos el mismo bloqueo que la retirada; una fuente retirada no
        # modifica marcadores de fuentes anteriores. El único I/O de red bajo
        # este bloqueo es el cambio de payload en tesis que sustituyen a otra.
        source = db.scalar(select(KnowledgeRagSource).where(*scope).with_for_update())
        if source is None:
            raise LookupError(f"knowledge source {source_id} disappeared")
        db.execute(delete(KnowledgeRagParent).where(KnowledgeRagParent.source_id == source_id))
        for p in parents:
            db.add(KnowledgeRagParent(
                id=p.id, tenant_id=tenant_id, source_id=source_id, ordinal=p.ordinal,
                text=p.text, text_sha256=p.text_sha256, section_path=list(p.section_path),
                page_start=p.page_start, page_end=p.page_end,
            ))
        source.status = SOURCE_STATUS_INDEXED
        source.extractor = extractor
        source.parent_count = len(parents)
        source.chunk_count = len(children)
        source.warnings = list(warnings)
        source.error = None
        source.indexed_at = datetime.now(UTC)
        db.flush()
        if superseded_source_ids:
            store.mark_not_latest(tenant_id, list(superseded_source_ids))
        db.commit()
    except Exception:
        db.rollback()
        # Si una retirada ocurrió después del preflight, el último upsert pudo
        # llegar después de la purga, incluso si la respuesta de Qdrant falló.
        try:
            if not source_is_live():
                store.delete_source(tenant_id, source_id)
        except Exception:
            logger.warning("cannot verify or clean raced vectors for source %s", source_id, exc_info=True)
        raise
    return {
        "status": "ok",
        "source_id": source_id,
        "parents": len(parents),
        "chunks": len(children),
        "embedded_chunks": embedded,
        "resumed_chunks": resumed,
        "max_chunk_tokens": max(c.token_count for c in children),
        "warnings": list(warnings),
    }


def parent_resolver(db: Session) -> Callable[[Sequence[str]], dict[str, tuple[str, str]]]:
    def resolve(ids: Sequence[str]) -> dict[str, tuple[str, str]]:
        if not ids:
            return {}
        rows = list(db.scalars(select(KnowledgeRagParent).where(KnowledgeRagParent.id.in_(list(ids)))).all())
        # La busqueda sigue con reranker/embeddings: cerrar aqui la lectura evita
        # una transaccion idle durante esos segundos (IdleInTransactionSessionTimeout).
        resolved = {r.id: (r.text, r.text_sha256) for r in rows}
        db.rollback()
        return resolved

    return resolve
