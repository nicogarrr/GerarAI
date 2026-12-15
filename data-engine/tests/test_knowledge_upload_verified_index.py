"""The Library upload route queues the committed SQL snapshot for RAG v2."""

import asyncio
import io
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from starlette.datastructures import Headers, UploadFile

from app.api.routes import knowledge as routes
from app.core.database import Base
from app.models import KnowledgeChunk, KnowledgeDocument, Tenant
from app.models.knowledge_rag import KnowledgeRagSource
from app.services import knowledge_library_service as library


@pytest.fixture
def upload_db(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'upload.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        tenant = Tenant(external_id="library-upload")
        db.add(tenant)
        db.commit()
        db.info.update(tenant_id=tenant.id, user_id="operator")
        monkeypatch.setattr(library.DocumentStore, "put_bytes", lambda *a, **kw: None)
        monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_INGEST", "0")
        yield db
    engine.dispose()


def _upload(db, *, previous_id=None, content=b"Investing evidence preserved with provenance and a stable timeline."):
    return asyncio.run(routes.upload_document(
        title="Library note", document_type="personal_note", collection_id=None,
        author=None, source_url=None, publication_date=None, language="en", ticker=None,
        version_of_document_id=previous_id, visibility="tenant_private", db=db,
        file=UploadFile(io.BytesIO(content),
                        filename="note.txt", headers=Headers({"content-type": "text/plain"})),
    ))


def _broker(monkeypatch, send, *, enabled=True):
    from app.services.knowledge_rag import runtime
    from app.workers.knowledge_rag_actors import ingest_knowledge_source

    monkeypatch.setattr(runtime, "get_settings", lambda: SimpleNamespace(knowledge_rag_enabled=enabled))
    monkeypatch.setattr(ingest_knowledge_source, "send", send)


def test_upload_dispatch_reads_the_committed_new_document(upload_db, monkeypatch):
    seen = []

    def send(source_id, *, tenant_id, user_id):
        with Session(upload_db.get_bind()) as check:
            source = check.get(KnowledgeRagSource, source_id)
            assert source is not None and source.tenant_id == tenant_id == upload_db.info["tenant_id"]
            assert user_id == upload_db.info["user_id"]
            _, _, marker_id = source.filename.split(":")
            doc = check.get(KnowledgeDocument, int(marker_id))
            assert doc is not None and doc.tenant_id == tenant_id
            assert check.scalar(select(KnowledgeChunk.id).where(KnowledgeChunk.knowledge_document_id == doc.id))
            assert source.status == "queued" and source.rights == "private_use"
            seen.append(doc.id)

    _broker(monkeypatch, send)
    result = _upload(upload_db)
    assert seen == [result["knowledge_document_id"]]
    with pytest.raises(HTTPException) as exc:
        _upload(upload_db)
    assert exc.value.status_code == 409
    assert seen == [result["knowledge_document_id"]]


def test_flag_off_does_not_create_a_source(upload_db, monkeypatch):
    def send(*args, **kwargs):
        pytest.fail("flag off must not enqueue")

    _broker(monkeypatch, send, enabled=False)
    assert _upload(upload_db)["status"] == "ingested"
    assert upload_db.scalar(select(KnowledgeRagSource.id)) is None


def test_upload_keeps_the_document_when_enqueue_fails(upload_db, monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("backend queue offline")

    _broker(monkeypatch, fail)
    result = _upload(upload_db)
    assert result["status"] == "ingested"
    assert upload_db.get(KnowledgeDocument, result["knowledge_document_id"]) is not None
    source = upload_db.scalar(select(KnowledgeRagSource))
    assert source is not None and source.status == "failed"
    assert source.error == "Queue dispatch failed: RuntimeError"


def test_replacement_withdraws_old_source_before_queueing_new_snapshot(upload_db, monkeypatch):
    from app.services.knowledge_rag import library_index, withdrawal

    _broker(monkeypatch, lambda *args, **kwargs: None)
    first = _upload(upload_db)["knowledge_document_id"]
    prev_source = upload_db.scalar(select(KnowledgeRagSource))
    assert prev_source is not None
    source_id = prev_source.id
    seen = []

    def purge(tenant_id, source_ids):
        with Session(upload_db.get_bind()) as check:
            assert check.get(KnowledgeRagSource, source_id) is None
        seen.append(("purge", tenant_id, source_ids))

    def send(new_source_id, **kwargs):
        with Session(upload_db.get_bind()) as check:
            assert check.scalar(select(KnowledgeRagSource.id).where(
                KnowledgeRagSource.source_uri == f"legacy://knowledge/{first}",
            )) is None
            parent = check.get(KnowledgeDocument, first)
            assert parent.metadata_["upload"]["is_latest"] is False
        seen.append(("queue", new_source_id))

    monkeypatch.setattr(withdrawal, "purge_vectors", purge)
    _broker(monkeypatch, send)
    second = _upload(upload_db, previous_id=first, content=b"The new version supersedes the old investing evidence with new records.")
    assert second["supersedes_document_id"] == first
    # A delayed dispatch for the first upload cannot recreate its old source.
    library_index.queue_library_document(upload_db, first)
    sources = upload_db.scalars(select(KnowledgeRagSource)).all()
    assert len(sources) == 1 and sources[0].source_uri == f"legacy://knowledge/{second['knowledge_document_id']}"
    assert seen == [("purge", upload_db.info["tenant_id"], [source_id]), ("queue", sources[0].id)]


def test_upload_snapshot_is_indexable_via_the_existing_worker(upload_db, monkeypatch):
    from qdrant_client import QdrantClient

    from app.core.config import Settings
    from app.services.knowledge_rag.chunking import ChunkConfig
    from app.services.knowledge_rag.jobs import run_ingest_job
    from app.services.knowledge_rag.store import KnowledgeStore
    from tests.knowledge_rag_helpers import FakeEmbedder, fake_count

    sent = []
    _broker(monkeypatch, lambda source_id, **kwargs: sent.append((source_id, kwargs)))
    _upload(upload_db)
    source_id, identity = sent[0]
    embedder = FakeEmbedder()
    store = KnowledgeStore(QdrantClient(":memory:"), "upload", dims=len(embedder.dense_query("investing")))
    with Session(upload_db.get_bind(), info=identity) as worker_db:
        out = run_ingest_job(
            worker_db, source_id, Settings(_env_file=None, knowledge_rag_enabled=True),
            store=store, embedder=embedder, counter=fake_count,
            config=ChunkConfig(child_max_tokens=50, child_overlap_tokens=8, parent_max_tokens=120),
        )
        assert out["status"] == "ok" and out["chunks"] > 0
        assert worker_db.get(KnowledgeRagSource, source_id).status == "indexed"
    assert store.client.count(store.collection, exact=True).count == out["chunks"]


def test_delayed_dispatch_refuses_a_superseded_document(upload_db, monkeypatch):
    from app.services.knowledge_rag.library_index import queue_library_document

    sent = []
    _broker(monkeypatch, lambda *args, **kwargs: sent.append(args), enabled=False)
    doc_id = _upload(upload_db)["knowledge_document_id"]
    doc = upload_db.get(KnowledgeDocument, doc_id)
    doc.metadata_ = {**doc.metadata_, "upload": {**doc.metadata_["upload"], "is_latest": False}}
    upload_db.commit()
    _broker(monkeypatch, lambda *args, **kwargs: sent.append(args))
    queue_library_document(upload_db, doc_id)
    assert sent == []
    assert upload_db.scalar(select(KnowledgeRagSource.id)) is None
