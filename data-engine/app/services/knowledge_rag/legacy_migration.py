"""Migracion de la biblioteca legacy (KnowledgeDocument/KnowledgeChunk) al RAG v2.

El corpus historico ya esta extraido y troceado en Postgres: re-extraer los
ficheros con Docling costaria horas y perderia las paginas ya resueltas. Esta
migracion reconstruye un ``ExtractedDocument`` con esos chunks (seccion y
pagina incluidas) y lo pasa por el MISMO pipeline de indexado del RAG v2:
chunking padre/hijo, e5-large, BM25 y Qdrant ``knowledge_rag_v2``.

Reglas de procedencia (nunca se inventa):
- ``rights``: los tipos privados y ``visibility=tenant_private`` quedan en
  ``private_use``; un documento marcado ``public=true`` con licencia declarada
  pasa a ``open_license`` (o ``public_domain`` si la licencia lo dice); el resto
  se queda en ``unknown`` y no se comparte.
- ``source_sha256`` es el checksum del fichero original cuando existe; si no,
  el sha256 del texto migrado.
- ``published_date`` solo si el legacy la tenia. ``as_of`` no se rellena: la
  doctrina es ``evergreen`` y no se fabrica una fecha de validez.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import KnowledgeChunk, KnowledgeDocument
from app.models.knowledge_rag import (
    SOURCE_STATUS_INDEXED,
    SOURCE_STATUS_PROCESSING,
    KnowledgeRagParent,
    KnowledgeRagSource,
)
from app.services.knowledge_rag.chunking import ChunkConfig
from app.services.knowledge_rag.domain import (
    Block,
    ChildChunk,
    DocType,
    ExtractedDocument,
    ParentChunk,
    Section,
    SourceMetadata,
    payload_for_child,
    sha256_hex,
    stable_id,
)
from app.services.knowledge_rag.embedding import Embedder
from app.services.knowledge_rag.ingest import (
    index_extracted_source,
    mark_failed,
    register_source_record,
)
from app.services.knowledge_rag.store import KnowledgeStore
from app.services.knowledge_rag.tokens import TokenCounter

LEGACY_EXTRACTOR = "legacy-knowledge-chunks"
LEGACY_SOURCE_PREFIX = "legacy://knowledge/"

PRIVATE_LEGACY_TYPES = frozenset({"own_thesis", "personal_note", "personal_postmortem"})

DOC_TYPE_MAP: dict[str, DocType] = {
    "fund_letter": DocType.LETTER,
    "book": DocType.BOOK,
    "article": DocType.ARTICLE,
    "paper": DocType.ARTICLE,
    "sector_report": DocType.MEMO,
    "third_party_thesis": DocType.ARTICLE,
    "own_thesis": DocType.ARTICLE,
    "historical_case": DocType.ARTICLE,
    "personal_note": DocType.MEMO,
    "personal_postmortem": DocType.MEMO,
}

_HEX64 = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class MigrationItem:
    document_id: int
    title: str
    document_type: str
    chunks: int
    status: str
    detail: str | None = None


@dataclass
class MigrationSummary:
    tenant_id: int
    selected: int = 0
    migrated: int = 0
    skipped: int = 0
    failed: int = 0
    items: list[MigrationItem] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "tenant_id": self.tenant_id,
            "selected": self.selected,
            "migrated": self.migrated,
            "skipped": self.skipped,
            "failed": self.failed,
            "items": [item.__dict__ for item in self.items],
            "errors": self.errors,
        }


def doc_type_for(legacy_type: str) -> DocType:
    return DOC_TYPE_MAP.get((legacy_type or "").strip(), DocType.ARTICLE)


def rights_for(document: KnowledgeDocument) -> str:
    """Derechos v2 SIN inventar licencias: se derivan del flag y la licencia legacy."""
    meta = document.metadata_ if isinstance(document.metadata_, dict) else {}
    if document.document_type in PRIVATE_LEGACY_TYPES:
        return "private_use"
    if str(meta.get("visibility") or "").strip().lower() == "tenant_private":
        return "private_use"
    public = meta.get("public") is True or str(meta.get("public") or "").strip().lower() == "true"
    if public:
        license_text = str(meta.get("public_license") or meta.get("license") or "").strip().lower()
        if license_text:
            if "public_domain" in license_text or "public domain" in license_text or "cc0" in license_text:
                return "public_domain"
            return "open_license"
    return "unknown"


def legacy_sha256(document: KnowledgeDocument, chunks: Sequence[KnowledgeChunk]) -> str:
    checksum = str(document.checksum or "").strip().lower()
    if _HEX64.fullmatch(checksum):
        return checksum
    text = "\n\n".join(chunk.content for chunk in chunks)
    return sha256_hex(text)


def legacy_source_uri(document: KnowledgeDocument) -> str:
    for raw in (document.source_url, document.storage_uri):
        value = str(raw or "").strip()
        if value and len(value) <= 1000:
            return value
    return f"{LEGACY_SOURCE_PREFIX}{document.id}"


def legacy_filename(document: KnowledgeDocument) -> str:
    meta = document.metadata_ if isinstance(document.metadata_, dict) else {}
    raw = str(meta.get("filename") or "").strip()
    if not raw:
        for candidate in (document.source_url, document.storage_uri):
            name = Path(str(candidate or "")).name
            if name:
                raw = name
                break
    return (raw or f"legacy-{document.id}.txt")[:300]


def metadata_for(document: KnowledgeDocument) -> SourceMetadata:
    return SourceMetadata(
        title=str(document.title or "").strip()[:500],
        source_uri=legacy_source_uri(document),
        language=str(document.language or "").strip().lower(),
        doc_type=doc_type_for(document.document_type),
        rights=rights_for(document),
        author=(str(document.author or "").strip()[:300] or None),
        published_date=document.publication_date,
        ticker=(str(document.ticker or "").strip().upper()[:32] or None),
        entity_kind="thesis" if document.document_type == "own_thesis" else None,
    )


def extracted_from_chunks(document: KnowledgeDocument, chunks: Sequence[KnowledgeChunk]) -> ExtractedDocument:
    sections: list[Section] = []
    current_heading: tuple[str, ...] | None = None
    current_blocks: list[Block] = []

    def flush() -> None:
        nonlocal current_blocks
        if current_blocks:
            sections.append(Section(current_heading or (), current_blocks))
            current_blocks = []

    for chunk in chunks:
        text = (chunk.content or "").strip()
        if not text:
            continue
        heading_text = (chunk.section_title or "").strip()
        heading = (heading_text,) if heading_text else ()
        if current_heading is None or heading != current_heading:
            flush()
            current_heading = heading
        current_blocks.append(Block(text, page=chunk.page_number))
    flush()
    if not any(section.blocks for section in sections):
        raise ValueError("legacy document has no text chunks")
    return ExtractedDocument(
        sections=sections,
        extractor=LEGACY_EXTRACTOR,
        warnings=[
            "texto migrado desde knowledge_chunks; el fichero original no se re-extrajo con Docling",
        ],
    )


def index_legacy_chunks_source(
    db: Session,
    source_id: int,
    *,
    document: KnowledgeDocument,
    chunks: Sequence[KnowledgeChunk],
    meta: SourceMetadata,
    source_sha256: str,
    store: KnowledgeStore,
    embedder: Embedder,
    counter: TokenCounter,
    embed_batch: int = 16,
) -> dict[str, Any]:
    """Indexa 1:1 los chunks legacy como padres e hijos.

    shortcut: el chunk legacy (<=2.500 caracteres, dentro de la ventana de
    e5-large) se conserva literal en vez de re-trocearlo a 200/900 tokens;
    revisar si se necesita precision@1 o si el corpus crece. Mantiene offsets,
    pagina y verificacion de cita exacta, y evita 3,5x mas puntos.
    """
    db.rollback()
    tenant_id = document.tenant_id
    parents: list[ParentChunk] = []
    children: list[ChildChunk] = []
    namespace = f"{tenant_id if tenant_id is not None else 'none'}:{source_id}:{source_sha256}"
    for index, chunk in enumerate(chunks):
        text = (chunk.content or "").strip()
        if not text:
            continue
        section_path = ((chunk.section_title or "").strip(),) if (chunk.section_title or "").strip() else ()
        parent_id = stable_id(namespace, "legacy-p", index)
        child_id = stable_id(namespace, "legacy-c", index)
        page = chunk.page_number
        text_hash = sha256_hex(text)
        parents.append(
            ParentChunk(
                id=parent_id,
                ordinal=index,
                text=text,
                text_sha256=text_hash,
                section_path=section_path,
                page_start=page,
                page_end=page,
            )
        )
        children.append(
            ChildChunk(
                id=child_id,
                parent_id=parent_id,
                ordinal=index,
                text=text,
                embed_text=f"{meta.title}: {text}",
                char_start=0,
                char_end=len(text),
                text_sha256=text_hash,
                section_path=section_path,
                page_start=page,
                page_end=page,
                bboxes=[],
                token_count=max(int(counter(text)), 1),
            )
        )
    if not children:
        raise ValueError("legacy document has no text chunks")

    store.ensure_collection()
    store.delete_source(tenant_id, source_id)
    by_id = {parent.id: parent for parent in parents}
    batch_size = max(int(embed_batch), 1)
    for start in range(0, len(children), batch_size):
        batch = children[start : start + batch_size]
        texts = [child.embed_text for child in batch]
        store.upsert(
            [child.id for child in batch],
            embedder.dense_docs(texts, batch_size=batch_size),
            embedder.sparse_docs(texts),
            [
                payload_for_child(
                    child,
                    by_id[child.parent_id],
                    meta,
                    tenant_id=tenant_id,
                    source_id=source_id,
                    source_sha256=source_sha256,
                    extractor="legacy-chunks-direct",
                )
                for child in batch
            ],
        )

    source = db.get(KnowledgeRagSource, source_id)
    if source is None:
        raise LookupError(f"knowledge source {source_id} disappeared")
    db.execute(delete(KnowledgeRagParent).where(KnowledgeRagParent.source_id == source_id))
    for parent in parents:
        db.add(
            KnowledgeRagParent(
                id=parent.id,
                tenant_id=tenant_id,
                source_id=source_id,
                ordinal=parent.ordinal,
                text=parent.text,
                text_sha256=parent.text_sha256,
                section_path=list(parent.section_path),
                page_start=parent.page_start,
                page_end=parent.page_end,
            )
        )
    source.status = SOURCE_STATUS_INDEXED
    source.extractor = "legacy-chunks-direct"
    source.parent_count = len(parents)
    source.chunk_count = len(children)
    source.warnings = [
        "shortcut: chunks legacy 1:1 (<=2.500 caracteres, ventana e5-large); "
        "re-trocear a 200/900 si se necesita mas precision",
    ]
    source.error = None
    source.indexed_at = datetime.now(UTC)
    db.commit()
    result = {
        "status": "ok",
        "source_id": source_id,
        "parents": len(parents),
        "chunks": len(children),
        "max_chunk_tokens": max(child.token_count for child in children),
        "warnings": list(source.warnings),
    }
    db.rollback()
    return result


def select_legacy_documents(
    db: Session,
    *,
    tenant_id: int,
    include_own_thesis: bool = False,
    limit: int | None = None,
    document_ids: Sequence[int] = (),
) -> list[KnowledgeDocument]:
    stmt = select(KnowledgeDocument).where(KnowledgeDocument.tenant_id == tenant_id)
    if document_ids:
        stmt = stmt.where(KnowledgeDocument.id.in_(list(document_ids)))
    elif not include_own_thesis:
        stmt = stmt.where(KnowledgeDocument.document_type != "own_thesis")
    stmt = stmt.order_by(KnowledgeDocument.id)
    if limit is not None:
        stmt = stmt.limit(limit)
    return list(db.scalars(stmt).all())


def migrate_document(
    db: Session,
    document: KnowledgeDocument,
    *,
    store: KnowledgeStore,
    embedder: Embedder,
    counter: TokenCounter,
    config: ChunkConfig,
    skip_existing: bool = True,
    embed_batch: int = 16,
    direct_chunks: bool = False,
) -> MigrationItem:
    chunks = list(
        db.scalars(
            select(KnowledgeChunk)
            .where(KnowledgeChunk.knowledge_document_id == document.id)
            .order_by(KnowledgeChunk.chunk_index)
        ).all()
    )
    if not chunks:
        return MigrationItem(document.id, document.title, document.document_type, 0, "skipped", "sin chunks")

    source = None
    try:
        meta = metadata_for(document)
        sha = legacy_sha256(document, chunks)
        registered = register_source_record(
            db,
            sha256=sha,
            relative_path=legacy_filename(document),
            meta=meta,
            tenant_id=document.tenant_id,
        )
        source = registered.source
        if skip_existing and source.status == SOURCE_STATUS_INDEXED:
            return MigrationItem(
                document.id, document.title, document.document_type, len(chunks), "skipped", "ya indexado"
            )

        source.status = SOURCE_STATUS_PROCESSING
        source.error = None
        db.commit()
        db.rollback()
        if direct_chunks:
            result = index_legacy_chunks_source(
                db,
                source.id,
                document=document,
                chunks=chunks,
                meta=meta,
                source_sha256=sha,
                store=store,
                embedder=embedder,
                counter=counter,
                embed_batch=embed_batch,
            )
        else:
            extracted = extracted_from_chunks(document, chunks)
            result = index_extracted_source(
                db,
                source.id,
                extracted=extracted,
                tenant_id=document.tenant_id,
                source_sha256=sha,
                meta=meta,
                store=store,
                embedder=embedder,
                counter=counter,
                config=config,
                embed_batch=embed_batch,
            )
    except Exception as exc:  # noqa: BLE001 - un documento roto no detiene la migracion
        if source is not None:
            mark_failed(db, source.id, f"{type(exc).__name__}: {exc}")
        return MigrationItem(
            document.id,
            document.title,
            document.document_type,
            len(chunks),
            "failed",
            f"{type(exc).__name__}: {exc}"[:500],
        )
    return MigrationItem(
        document.id,
        document.title,
        document.document_type,
        len(chunks),
        "migrated",
        f"source_id={source.id} parents={result['parents']} children={result['chunks']}",
    )


def migrate_library(
    db: Session,
    *,
    tenant_id: int,
    store: KnowledgeStore,
    embedder: Embedder,
    counter: TokenCounter,
    config: ChunkConfig,
    documents: Iterable[KnowledgeDocument] | None = None,
    apply: bool = True,
    skip_existing: bool = True,
    embed_batch: int = 16,
    direct_chunks: bool = False,
    progress: Callable[[int, int, MigrationItem], None] | None = None,
) -> MigrationSummary:
    db.info["tenant_id"] = tenant_id
    selected = list(documents) if documents is not None else select_legacy_documents(db, tenant_id=tenant_id)
    summary = MigrationSummary(tenant_id=tenant_id, selected=len(selected))
    total = len(selected)
    for index, document in enumerate(selected, start=1):
        if not apply:
            chunk_count = int(
                db.scalar(
                    select(func.count())
                    .select_from(KnowledgeChunk)
                    .where(KnowledgeChunk.knowledge_document_id == document.id)
                )
                or 0
            )
            item = MigrationItem(
                document.id, document.title, document.document_type, chunk_count, "dry-run", "no se aplica"
            )
        else:
            item = migrate_document(
                db,
                document,
                store=store,
                embedder=embedder,
                counter=counter,
                config=config,
                skip_existing=skip_existing,
                embed_batch=embed_batch,
                direct_chunks=direct_chunks,
            )
        summary.items.append(item)
        if item.status == "migrated":
            summary.migrated += 1
        elif item.status == "failed":
            summary.failed += 1
            summary.errors.append({"document_id": item.document_id, "detail": item.detail})
        else:
            summary.skipped += 1
        if progress is not None:
            progress(index, total, item)
    return summary


def verify_migration(
    db: Session,
    *,
    tenant_id: int,
    store: KnowledgeStore,
    documents: Iterable[KnowledgeDocument],
) -> dict[str, Any]:
    """Comprueba fuentes indexadas, padres en Postgres y puntos en Qdrant."""
    selected = list(documents)
    shas: list[str] = []
    for document in selected:
        chunks = list(
            db.scalars(
                select(KnowledgeChunk)
                .where(KnowledgeChunk.knowledge_document_id == document.id)
                .order_by(KnowledgeChunk.chunk_index)
            ).all()
        )
        if chunks:
            shas.append(legacy_sha256(document, chunks))
    unique_shas = list(dict.fromkeys(shas))

    sources = list(
        db.scalars(
            select(KnowledgeRagSource).where(
                KnowledgeRagSource.tenant_id == tenant_id,
                KnowledgeRagSource.sha256.in_(unique_shas),
            )
        ).all()
    ) if unique_shas else []
    source_ids = [source.id for source in sources]
    errors: list[str] = []
    if len(sources) != len(unique_shas):
        errors.append(f"fuentes registradas {len(sources)} != documentos con chunks {len(unique_shas)}")
    for source in sources:
        if source.status != SOURCE_STATUS_INDEXED:
            errors.append(f"source {source.id} en estado {source.status}")

    expected_points = sum(source.chunk_count for source in sources)
    expected_parents = sum(source.parent_count for source in sources)
    points = 0
    parents = 0
    if source_ids:
        from qdrant_client.models import FieldCondition, Filter, MatchAny, MatchValue

        points = int(
            store.client.count(
                collection_name=store.collection,
                count_filter=Filter(
                    must=[
                        FieldCondition(key="tenant_id", match=MatchValue(value=tenant_id)),
                        FieldCondition(key="source_id", match=MatchAny(any=source_ids)),
                    ]
                ),
                exact=True,
            ).count
        )
        parents = int(
            db.scalar(
                select(func.count())
                .select_from(KnowledgeRagParent)
                .where(
                    KnowledgeRagParent.tenant_id == tenant_id,
                    KnowledgeRagParent.source_id.in_(source_ids),
                )
            )
            or 0
        )
    if points != expected_points:
        errors.append(f"puntos Qdrant {points} != chunks declarados {expected_points}")
    if parents != expected_parents:
        errors.append(f"padres Postgres {parents} != padres declarados {expected_parents}")

    return {
        "tenant_id": tenant_id,
        "documents_with_chunks": len(unique_shas),
        "sources": len(sources),
        "source_ids": source_ids,
        "points": points,
        "expected_points": expected_points,
        "parents": parents,
        "expected_parents": expected_parents,
        "match": not errors,
        "errors": errors,
    }
