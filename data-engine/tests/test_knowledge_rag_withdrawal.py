"""Retirar una fuente v2 elimina los padres y retira sus vectores."""

from uuid import uuid4

import pytest
from qdrant_client import QdrantClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import Company, KnowledgeDocument, ThesisVersion
from app.models.knowledge_rag import KnowledgeRagParent, KnowledgeRagSource
from app.services import knowledge_library_service, thesis_knowledge_sync
from app.services.knowledge_rag import runtime
from app.services.knowledge_rag.ingest import parent_resolver
from app.services.knowledge_rag.store import KnowledgeStore
from tests.knowledge_rag_helpers import FakeEmbedder


@pytest.mark.parametrize("operation", ["delete", "private", "reject_without_legacy_document"])
def test_withdrawal_removes_v2_data(operation, monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    client = QdrantClient(":memory:")
    embedder = FakeEmbedder()
    store = KnowledgeStore(client, "fixture", dims=len(embedder.dense_query("dato")))
    store.ensure_collection()
    monkeypatch.setattr(runtime, "make_store", lambda _: store)
    monkeypatch.setattr(knowledge_library_service.KnowledgeLibraryService, "_delete_vector_points", lambda *_: None)
    with Session(engine, info={"tenant_id": 1}) as db:
        document = KnowledgeDocument(tenant_id=1, title="Prueba", document_type="own_thesis")
        db.add(document)
        db.flush()
        source_uri = (
            "app://theses/TEST/v3" if operation == "reject_without_legacy_document"
            else f"legacy://knowledge/{document.id}"
        )
        source = KnowledgeRagSource(
            tenant_id=1, title="Prueba", sha256="a" * 64, source_uri=source_uri,
            filename="prueba.md", language="es", doc_type="memo", corpus="dated",
            rights="private_use", status="indexed",
        )
        db.add(source)
        db.flush()
        source_id = source.id
        parent_id = str(uuid4())
        db.add(KnowledgeRagParent(
            id=parent_id, tenant_id=1, source_id=source_id, ordinal=0,
            text="dato", text_sha256="b" * 64,
        ))
        db.commit()
        store.upsert(
            [str(uuid4()), str(uuid4())],
            [embedder.dense_query("dato")] * 2,
            [embedder.sparse_query("dato")] * 2,
            [{"tenant_id": 1, "source_id": source_id}, {"tenant_id": 2, "source_id": source_id + 1}],
        )
        assert parent_id in parent_resolver(db)([parent_id])
        library = knowledge_library_service.KnowledgeLibraryService()
        if operation == "private":
            library.set_visibility(db, document, visibility="tenant_private")
        elif operation == "delete":
            library.delete_document(db, document)
        else:
            thesis_knowledge_sync._sync(
                db, Company(ticker="TEST"), ThesisVersion(tenant_id=1, version=3), published=False,
            )
        assert db.get(KnowledgeRagSource, source_id) is None
        assert parent_resolver(db)([parent_id]) == {}
        assert client.count("fixture", exact=True).count == 1


@pytest.mark.parametrize("scenario", ["ack_lost", "multi_batch", "one_batch"])
def test_withdrawal_during_vector_write_cleans_raced_points_without_superseding_other_sources(
    tmp_path, monkeypatch, scenario,
):
    from app.services.knowledge_rag.chunking import ChunkConfig
    from app.services.knowledge_rag.domain import Block, DocType, ExtractedDocument, Section, SourceMetadata
    from app.services.knowledge_rag.ingest import index_extracted_source
    from tests.knowledge_rag_helpers import fake_count

    engine = create_engine(f"sqlite:///{tmp_path / 'withdrawal.sqlite'}")
    Base.metadata.create_all(engine)
    store = KnowledgeStore(QdrantClient(":memory:"), "race")
    embedder = FakeEmbedder()
    store.ensure_collection()
    with Session(engine, info={"tenant_id": 1}) as db:
        document = KnowledgeDocument(tenant_id=1, title="Prueba", document_type="own_thesis")
        db.add(document)
        db.flush()
        doc_id = document.id
        source = KnowledgeRagSource(
            tenant_id=1, title="Prueba", sha256="a" * 64,
            source_uri=f"legacy://knowledge/{doc_id}", filename="prueba.md", language="es",
            doc_type="memo", corpus="dated", rights="private_use", status="processing",
        )
        db.add(source)
        db.flush()
        source_id = source.id
        db.commit()
        keeper = str(uuid4())
        store.upsert(
            [keeper], [embedder.dense_query("dato previo")], [embedder.sparse_query("dato previo")],
            [{"tenant_id": 1, "source_id": source_id + 1, "is_latest": True}],
        )
        monkeypatch.setattr(runtime, "make_store", lambda _: store)
        monkeypatch.setattr(knowledge_library_service.KnowledgeLibraryService, "_delete_vector_points", lambda *_: None)
        upsert = store.upsert
        calls = []

        def upsert_after_withdrawal(*args, **kwargs):
            calls.append("upsert")
            if len(calls) == 1:
                with Session(engine, info={"tenant_id": 1}) as withdrawal:
                    current = withdrawal.get(KnowledgeDocument, doc_id)
                    assert current is not None
                    knowledge_library_service.KnowledgeLibraryService.delete_document(withdrawal, current)
            upsert(*args, **kwargs)
            if scenario == "ack_lost":
                raise ConnectionError("upsert response failed after write")

        monkeypatch.setattr(store, "upsert", upsert_after_withdrawal)
        meta = SourceMetadata("Fixture", "app://theses/TEST/v3", "es", DocType.MEMO, "private_use")
        sections = [Section((str(i),), [Block(f"Bloque separado {i} con datos distintos " * 10)]) for i in range(2)]
        with pytest.raises((LookupError, ConnectionError)):
            index_extracted_source(
                db, source_id, extracted=ExtractedDocument(sections, "fake"), tenant_id=1,
                source_sha256="a" * 64, meta=meta, store=store, embedder=embedder, counter=fake_count,
                config=ChunkConfig(child_max_tokens=25, child_overlap_tokens=3, parent_max_tokens=60),
                superseded_source_ids=[source_id + 1], embed_batch=100 if scenario == "one_batch" else 1,
            )
        assert len(calls) == 1
        points, _ = store.client.scroll("race", with_payload=True, limit=100)
        assert [p.id for p in points] == [keeper]
        assert points[0].payload["is_latest"] is True
