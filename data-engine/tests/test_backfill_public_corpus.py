"""El backfill de la biblioteca pública solo toca el corpus libre declarado."""

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models import KnowledgeCollection, KnowledgeDocument, Tenant
from app.models.entities import Base
from scripts.backfill_public_corpus import backfill_public_corpus, public_corpus_metadata


def _world():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    db = Session(engine)
    db.add(Tenant(id=1, external_id="t1", name="T1"))
    db.add_all([
        KnowledgeCollection(id=10, tenant_id=1, name="Corpus", slug="corpus-libre-value-investing"),
        KnowledgeCollection(id=11, tenant_id=1, name="Private", slug="private"),
    ])
    db.add_all([
        KnowledgeDocument(
            id=1, tenant_id=1, collection_id=10, title="Carta pública", document_type="fund_letter",
            status="ready", source_url="https://example.com/carta.pdf",
        ),
        KnowledgeDocument(
            id=2, tenant_id=1, collection_id=10, title="Sin origen", document_type="fund_letter",
            status="ready", source_url=None,
        ),
        KnowledgeDocument(
            id=3, tenant_id=1, collection_id=10, title="Tesis privada", document_type="own_thesis",
            status="ready", source_url="https://example.com/tesis.pdf",
        ),
        KnowledgeDocument(
            id=4, tenant_id=1, collection_id=10, title="Carta privada", document_type="fund_letter",
            status="ready", source_url="https://example.com/privada.pdf",
            metadata_={"visibility": "tenant_private"},
        ),
        KnowledgeDocument(
            id=5, tenant_id=1, collection_id=10, title="Ya pública", document_type="fund_letter",
            status="ready", source_url="https://example.com/ya.pdf",
            metadata_={"public": True, "public_license": "public_investor_letter"},
        ),
    ])
    db.commit()
    return db


def test_only_the_public_corpus_is_marked_and_dry_run_writes_nothing():
    db = _world()
    try:
        preview = backfill_public_corpus(db, confirm=False)
        assert preview["candidates"] == 3
        assert preview["updated"] == 1
        assert preview["skipped"] == 2
        assert db.get(KnowledgeDocument, 1).metadata_ == {}

        applied = backfill_public_corpus(db, confirm=True)
        assert applied["updated"] == 1
        public = db.get(KnowledgeDocument, 1).metadata_
        assert public["public"] is True
        assert public["public_license"] == "public_investor_letter"
        assert public["visibility"] == "public"
        assert db.get(KnowledgeDocument, 2).metadata_ == {}
        assert db.get(KnowledgeDocument, 3).metadata_ == {}
        assert db.get(KnowledgeDocument, 4).metadata_ == {"visibility": "tenant_private"}
    finally:
        db.close()


def test_metadata_helper_never_overrides_private_or_existing_public():
    assert public_corpus_metadata({"visibility": "tenant_private"}) is None
    assert public_corpus_metadata({"public": False}) is None
    assert public_corpus_metadata({"public": True, "license": "CC-BY"}) is None
    assert public_corpus_metadata({}) == {
        "public": True,
        "public_license": "public_investor_letter",
        "visibility": "public",
    }
