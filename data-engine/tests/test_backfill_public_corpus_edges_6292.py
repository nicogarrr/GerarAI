"""Bordes del backfill de la biblioteca publica (#6292): solo tests."""

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models import KnowledgeCollection, KnowledgeDocument, Tenant
from app.models.entities import Base
from scripts.backfill_public_corpus import (
    CORPUS_SLUG,
    PUBLIC_LICENSE,
    backfill_public_corpus,
    public_corpus_metadata,
)

URL = "https://example.com/{}.pdf"


def _doc(doc_id: int, collection_id: int, *, status="ready", metadata=None, dtype="fund_letter"):
    return KnowledgeDocument(
        id=doc_id, tenant_id=1, collection_id=collection_id, title=f"Doc {doc_id}",
        document_type=dtype, status=status, source_url=URL.format(doc_id), metadata_=metadata,
    )


def _db(*docs):
    engine = create_engine(
        "sqlite+pysqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    db = Session(engine)
    db.add(Tenant(id=1, external_id="t1", name="T1"))
    db.add_all([
        KnowledgeCollection(id=10, tenant_id=1, name="Corpus", slug=CORPUS_SLUG),
        KnowledgeCollection(id=11, tenant_id=1, name="Otra", slug="otra-coleccion"),
    ])
    db.add_all(docs)
    db.commit()
    return db


def test_slug_is_the_declared_corpus():
    assert CORPUS_SLUG == "corpus-libre-value-investing"


def test_document_of_another_collection_is_never_touched_nor_counted():
    db = _db(_doc(1, 10), _doc(2, 11))
    try:
        result = backfill_public_corpus(db, confirm=True)
        assert result["candidates"] == 1
        assert result["updated"] == 1
        assert db.get(KnowledgeDocument, 1).metadata_["public"] is True
        assert not db.get(KnowledgeDocument, 2).metadata_
        dry = backfill_public_corpus(db, confirm=False)
        assert 2 not in (dry["document_ids"] or []) and dry["candidates"] == 1
    finally:
        db.close()


def test_only_ready_documents_are_candidates():
    docs = [_doc(1, 10)] + [
        _doc(i, 10, status=status)
        for i, status in enumerate(["processing", "failed", "pending", "archived"], start=2)
    ]
    db = _db(*docs)
    try:
        result = backfill_public_corpus(db, confirm=True)
        assert result == {"candidates": 1, "updated": 1, "skipped": 0, "document_ids": None}
        for doc_id in (2, 3, 4, 5):
            assert not db.get(KnowledgeDocument, doc_id).metadata_
    finally:
        db.close()


def test_no_corpus_collection_means_nothing_to_do():
    db = _db()
    try:
        for row in db.query(KnowledgeCollection).all():
            db.delete(row)
        db.commit()
        assert backfill_public_corpus(db, confirm=True) == {"candidates": 0, "updated": 0, "skipped": 0}
    finally:
        db.close()


def test_public_true_with_empty_license_is_completed_not_skipped():
    for empty in ("", "   ", None):
        meta = {"public": True, "public_license": empty}
        assert public_corpus_metadata(meta) == {
            "public": True, "public_license": PUBLIC_LICENSE, "visibility": "public",
        }
    assert public_corpus_metadata({"public": True}) == {
        "public": True, "public_license": PUBLIC_LICENSE, "visibility": "public",
    }
    assert public_corpus_metadata({"public": True, "license": "   "})["public_license"] == PUBLIC_LICENSE


def test_public_true_with_empty_license_is_updated_by_the_backfill_and_keeps_other_keys():
    db = _db(_doc(1, 10, metadata={"public": True, "public_license": "", "autor": "X"}))
    try:
        result = backfill_public_corpus(db, confirm=True)
        assert (result["updated"], result["skipped"]) == (1, 0)
        meta = db.get(KnowledgeDocument, 1).metadata_
        assert meta == {
            "public": True, "public_license": PUBLIC_LICENSE, "visibility": "public", "autor": "X",
        }
    finally:
        db.close()


def test_public_true_with_a_real_license_is_left_alone():
    db = _db(_doc(1, 10, metadata={"public": True, "public_license": "CC-BY"}))
    try:
        result = backfill_public_corpus(db, confirm=True)
        assert (result["updated"], result["skipped"]) == (0, 1)
        assert db.get(KnowledgeDocument, 1).metadata_ == {"public": True, "public_license": "CC-BY"}
    finally:
        db.close()
