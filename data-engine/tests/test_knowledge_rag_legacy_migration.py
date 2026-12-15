"""Migracion de knowledge_documents/chunks legacy al RAG v2 (SQLite + Qdrant memoria)."""

from __future__ import annotations

import importlib.util
import sys
from datetime import date
from pathlib import Path

from qdrant_client import QdrantClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import KnowledgeChunk, KnowledgeDocument
from app.models.knowledge_rag import KnowledgeRagParent, KnowledgeRagSource
from app.services.knowledge_rag.chunking import ChunkConfig
from app.services.knowledge_rag.legacy_migration import (
    LEGACY_EXTRACTOR,
    MigrationSummary,
    doc_type_for,
    extracted_from_chunks,
    legacy_filename,
    legacy_sha256,
    legacy_source_uri,
    metadata_for,
    migrate_document,
    migrate_library,
    rights_for,
    select_legacy_documents,
    verify_migration,
)
from app.services.knowledge_rag.store import KnowledgeStore
from tests.knowledge_rag_helpers import FakeEmbedder, fake_count

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "migrate_legacy_knowledge_to_rag_v2",
    ROOT / "scripts" / "migrate_legacy_knowledge_to_rag_v2.py",
)
assert SPEC and SPEC.loader
SCRIPT = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = SCRIPT
SPEC.loader.exec_module(SCRIPT)

SHA = "ab" * 32
CONFIG = ChunkConfig(child_max_tokens=40, child_overlap_tokens=8, parent_max_tokens=160)


def _engine():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(
        engine,
        tables=[
            KnowledgeDocument.__table__,
            KnowledgeChunk.__table__,
            KnowledgeRagSource.__table__,
            KnowledgeRagParent.__table__,
        ],
    )
    return engine


def _db(engine) -> Session:
    session = Session(engine)
    session.info["tenant_id"] = 2
    return session


def _document(
    db: Session,
    *,
    document_id: int = 1,
    tenant_id: int = 2,
    document_type: str = "fund_letter",
    language: str = "es",
    title: str = "Carta de prueba",
    checksum: str = SHA,
    metadata: dict | None = None,
) -> KnowledgeDocument:
    document = KnowledgeDocument(
        id=document_id,
        tenant_id=tenant_id,
        title=title,
        author="Autora",
        document_type=document_type,
        language=language,
        status="ready",
        checksum=checksum,
        source_url=f"https://example.test/{document_id}.pdf",
        publication_date=date(2025, 3, 1),
        metadata_=metadata if metadata is not None else {"filename": f"carta-{document_id}.pdf"},
    )
    db.add(document)
    db.commit()
    return document


def _chunks(db: Session, document: KnowledgeDocument, rows: list[tuple[str, str | None, int | None]]) -> None:
    for index, (content, section, page) in enumerate(rows):
        db.add(
            KnowledgeChunk(
                tenant_id=document.tenant_id,
                knowledge_document_id=document.id,
                chunk_index=index,
                content=content,
                page_number=page,
                section_title=section,
                token_count=len(content.split()),
                metadata_={},
            )
        )
    db.commit()


def _store(name: str = "legacy_test") -> KnowledgeStore:
    store = KnowledgeStore(QdrantClient(":memory:"), name)
    store.ensure_collection()
    return store


def test_document_to_extracted_keeps_sections_pages_and_original_checksum() -> None:
    engine = _engine()
    db = _db(engine)
    try:
        document = _document(
            db,
            metadata={"filename": "carta.pdf", "public": True, "public_license": "public_investor_letter"},
        )
        rows = [
            ("Primer parrafo de la carta con suficiente texto para trocear.", "Introduccion", 1),
            ("Segundo parrafo de la misma seccion.", "Introduccion", 2),
            ("Parrafo de otra seccion.", "Margen de seguridad", 3),
        ]
        _chunks(db, document, rows)
        chunks = list(db.scalars(select(KnowledgeChunk).order_by(KnowledgeChunk.chunk_index)).all())

        extracted = extracted_from_chunks(document, chunks)
        assert [section.heading_path for section in extracted.sections] == [
            ("Introduccion",),
            ("Margen de seguridad",),
        ]
        assert [block.page for block in extracted.sections[0].blocks] == [1, 2]
        assert extracted.extractor == LEGACY_EXTRACTOR
        assert legacy_sha256(document, chunks) == SHA
        assert legacy_source_uri(document) == "https://example.test/1.pdf"
        assert legacy_filename(document) == "carta.pdf"

        meta = metadata_for(document)
        assert meta.doc_type.value == "letter"
        assert meta.rights == "open_license"
        assert meta.published_date == date(2025, 3, 1)
        assert meta.as_of is None
    finally:
        db.close()


def test_rights_and_doc_type_are_derived_without_inventing_licenses() -> None:
    assert doc_type_for("fund_letter").value == "letter"
    assert doc_type_for("book").value == "book"
    assert doc_type_for("third_party_thesis").value == "article"
    assert doc_type_for("desconocido").value == "article"

    public = KnowledgeDocument(document_type="fund_letter", metadata_={"public": True, "public_license": "x"})
    assert rights_for(public) == "open_license"
    public_domain = KnowledgeDocument(
        document_type="book", metadata_={"public": True, "public_license": "public domain"}
    )
    assert rights_for(public_domain) == "public_domain"
    private_type = KnowledgeDocument(document_type="own_thesis", metadata_={"public": True, "license": "x"})
    assert rights_for(private_type) == "private_use"
    private_visibility = KnowledgeDocument(
        document_type="article", metadata_={"public": True, "license": "x", "visibility": "tenant_private"}
    )
    assert rights_for(private_visibility) == "private_use"
    no_license = KnowledgeDocument(document_type="article", metadata_={"public": True})
    assert rights_for(no_license) == "unknown"
    not_public = KnowledgeDocument(document_type="article", metadata_={})
    assert rights_for(not_public) == "unknown"


def test_migrate_document_indexes_children_parents_and_public_payload() -> None:
    engine = _engine()
    db = _db(engine)
    store = _store()
    try:
        document = _document(
            db,
            metadata={"filename": "carta.pdf", "public": True, "public_license": "public_investor_letter"},
        )
        _chunks(db, document, [
            ("El margen de seguridad protege contra errores de valoracion. " * 3, "Margen", 1),
            ("La paciencia es una ventaja competitiva en inversión. " * 3, "Paciencia", 2),
        ])

        item = migrate_document(
            db, document, store=store, embedder=FakeEmbedder(), counter=fake_count, config=CONFIG
        )
        assert item.status == "migrated", item.detail
        source = db.scalar(select(KnowledgeRagSource))
        assert source is not None and source.status == "indexed"
        assert source.rights == "open_license"
        assert source.extractor == LEGACY_EXTRACTOR
        assert source.parent_count >= 1 and source.chunk_count >= 2
        assert db.scalar(select(KnowledgeRagParent.id)) is not None

        points, _ = store.client.scroll(store.collection, limit=100, with_payload=True)
        assert len(points) == source.chunk_count
        payloads = [point.payload for point in points]
        assert {payload["public_shared"] for payload in payloads} == {True}
        assert {payload["title"] for payload in payloads} == {"Carta de prueba"}
        assert {payload["section_path"][0] for payload in payloads} == {"Margen", "Paciencia"}

        again = migrate_document(
            db, document, store=store, embedder=FakeEmbedder(), counter=fake_count, config=CONFIG
        )
        assert again.status == "skipped" and again.detail == "ya indexado"
        assert len(store.client.scroll(store.collection, limit=100)[0]) == len(points)

        verification = verify_migration(db, tenant_id=2, store=store, documents=[document])
        assert verification["match"] is True
        assert verification["points"] == verification["expected_points"] == source.chunk_count
        assert verification["parents"] == verification["expected_parents"] == source.parent_count
    finally:
        db.close()


def test_invalid_language_fails_without_stopping_the_library() -> None:
    engine = _engine()
    db = _db(engine)
    store = _store()
    try:
        broken = _document(db, document_id=1, language="fr")
        _chunks(db, broken, [("Texte en francais sans langue supportee.", None, None)])
        good = _document(db, document_id=2)
        _chunks(db, good, [("Carta en espanol con contenido suficiente.", None, None)])

        summary = migrate_library(
            db,
            tenant_id=2,
            store=store,
            embedder=FakeEmbedder(),
            counter=fake_count,
            config=CONFIG,
            documents=select_legacy_documents(db, tenant_id=2),
        )
        assert summary.migrated == 1
        assert summary.failed == 1
        assert summary.errors[0]["document_id"] == 1
        # La validacion de metadatos ocurre antes de crear la fuente: no queda
        # una fila a medias, solo el error reportado.
        assert db.scalar(
            select(KnowledgeRagSource).where(KnowledgeRagSource.source_uri == "https://example.test/1.pdf")
        ) is None
    finally:
        db.close()


def test_direct_chunks_guarda_un_padre_y_un_hijo_por_chunk() -> None:
    engine = _engine()
    db = _db(engine)
    store = _store("legacy_direct")
    try:
        document = _document(db)
        _chunks(db, document, [
            ("Primer chunk legacy con su pagina.", "Intro", 1),
            ("Segundo chunk legacy de otra seccion.", "Margen", 2),
        ])
        item = migrate_document(
            db,
            document,
            store=store,
            embedder=FakeEmbedder(),
            counter=fake_count,
            config=CONFIG,
            direct_chunks=True,
        )
        assert item.status == "migrated", item.detail
        source = db.scalar(select(KnowledgeRagSource))
        assert source.extractor == "legacy-chunks-direct"
        assert source.parent_count == source.chunk_count == 2
        points, _ = store.client.scroll(store.collection, limit=100, with_payload=True)
        assert len(points) == 2
        assert {point.payload["text"] for point in points} == {
            "Primer chunk legacy con su pagina.",
            "Segundo chunk legacy de otra seccion.",
        }
        assert {point.payload["page_start"] for point in points} == {1, 2}
        verification = verify_migration(db, tenant_id=2, store=store, documents=[document])
        assert verification["match"] is True
    finally:
        db.close()


def test_select_legacy_documents_excludes_own_thesis_and_empty_chunks_are_skipped() -> None:
    engine = _engine()
    db = _db(engine)
    store = _store()
    try:
        doctrine = _document(db, document_id=1)
        _chunks(db, doctrine, [("Doctrina suficiente para indexar.", None, 1)])
        thesis = _document(db, document_id=2, document_type="own_thesis")
        _chunks(db, thesis, [("Tesis propia que no se migra por defecto.", None, 1)])
        empty = _document(db, document_id=3)

        selected = select_legacy_documents(db, tenant_id=2)
        assert [document.id for document in selected] == [1, 3]
        with_thesis = select_legacy_documents(db, tenant_id=2, include_own_thesis=True)
        assert [document.id for document in with_thesis] == [1, 2, 3]

        summary = migrate_library(
            db,
            tenant_id=2,
            store=store,
            embedder=FakeEmbedder(),
            counter=fake_count,
            config=CONFIG,
            documents=selected,
        )
        assert summary.migrated == 1
        assert summary.skipped == 1
        assert summary.items[-1].detail == "sin chunks"
    finally:
        db.close()


def test_dry_run_does_not_touch_postgres_or_qdrant() -> None:
    engine = _engine()
    db = _db(engine)
    store = _store()
    try:
        document = _document(db)
        _chunks(db, document, [("Contenido de la carta.", None, 1)])
        selected = select_legacy_documents(db, tenant_id=2)
        summary = migrate_library(
            db,
            tenant_id=2,
            store=store,
            embedder=FakeEmbedder(),
            counter=fake_count,
            config=CONFIG,
            documents=selected,
            apply=False,
        )
        assert isinstance(summary, MigrationSummary)
        assert summary.selected == 1 and summary.skipped == 1
        assert summary.items[0].status == "dry-run"
        assert summary.items[0].chunks == 1
        assert db.scalar(select(KnowledgeRagSource.id)) is None
        assert store.client.count(store.collection).count == 0
    finally:
        db.close()


def test_cli_dry_run_prints_estimate_and_does_not_write() -> None:
    engine = _engine()
    db = _db(engine)
    store = _store()
    try:
        document = _document(db)
        _chunks(db, document, [("Contenido de la carta.", None, 1)])
        exit_code = SCRIPT.main(
            ["--tenant-id", "2"],
            db=db,
            store=store,
            embedder=FakeEmbedder(),
            counter=fake_count,
            config=CONFIG,
        )
        assert exit_code == 0
        assert db.scalar(select(KnowledgeRagSource.id)) is None
    finally:
        db.close()


def test_document_ids_file_se_suma_a_los_ids_y_deduplica(tmp_path: Path) -> None:
    ids_file = tmp_path / "ids.txt"
    ids_file.write_text("2\n1\n2\n\n", encoding="utf-8")
    args = type("Args", (), {"document_id": [3], "document_ids_file": str(ids_file)})()
    assert SCRIPT._document_ids(args) == (3, 2, 1)


def test_migration_selection_excludes_pending_and_superseded_even_when_pinned():
    with _db(_engine()) as db:
        _document(db, document_id=1)
        _document(db, document_id=2, metadata={"upload": {"is_latest": False}})
        pending = _document(db, document_id=3)
        pending.status = "pending"
        db.commit()
        selected = select_legacy_documents(db, tenant_id=2, document_ids=(1, 2, 3))
        assert [doc.id for doc in selected] == [1]


def test_verify_migration_does_not_attest_an_empty_corpus():
    with _db(_engine()) as db:
        result = verify_migration(db, tenant_id=2, store=_store(), documents=[])
        assert result["match"] is False
        assert "no hay documentos" in result["errors"][0]


def test_verify_migration_reports_offsetting_source_count_errors():
    with _db(_engine()) as db:
        store = _store()
        first = _document(db, document_id=1, checksum="aa" * 32)
        second = _document(db, document_id=2, checksum="bb" * 32)
        for doc in (first, second):
            _chunks(db, doc, [("Carta con un pasaje suficientemente largo para indexarlo.", None, 1)])
        summary = migrate_library(db, tenant_id=2, documents=(first, second), store=store,
                                  embedder=FakeEmbedder(), counter=fake_count, config=CONFIG)
        assert summary.migrated == 2
        a, b = db.scalars(select(KnowledgeRagSource).order_by(KnowledgeRagSource.id)).all()
        a.chunk_count -= 1
        b.chunk_count += 1
        a.parent_count -= 1
        b.parent_count += 1
        db.commit()
        result = verify_migration(db, tenant_id=2, store=store, documents=(first, second))
        assert result["points"] == result["expected_points"]
        assert result["parents"] == result["expected_parents"]
        assert result["match"] is False
        assert len(result["errors"]) == 4
