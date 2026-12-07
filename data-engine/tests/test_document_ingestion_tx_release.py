"""EV-5007: ingest_bytes no mantiene transaccion abierta durante parseo, almacen ni LLM."""
from uuid import uuid4

import pytest
from sqlalchemy import delete, select

from app.core.database import SessionLocal, init_db
from app.models import Document, DocumentChunk
from app.seed import seed
from app.services import document_ingestion_service as mod
from app.services.document_ingestion_service import DocumentIngestionService

SOURCE_TYPE = "test_tx_release"


@pytest.fixture
def db():
    init_db()
    seed()
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        ids = list(session.scalars(select(Document.id).where(Document.source_type == SOURCE_TYPE)))
        if ids:
            session.execute(delete(DocumentChunk).where(DocumentChunk.document_id.in_(ids)))
            session.execute(delete(Document).where(Document.id.in_(ids)))
        session.commit()
        session.close()


def _spy(monkeypatch, db):
    seen = {}
    svc = DocumentIngestionService
    real_parse, real_meta = svc._parse, svc._jev_doc_type_meta

    def parse(self, *a, **k):
        seen["parse"] = db.in_transaction()
        return real_parse(self, *a, **k)

    def meta(text):
        seen["jev"] = db.in_transaction()
        return real_meta(text)

    class Store:
        def put_bytes(self, *a, **k):
            seen["store"] = db.in_transaction()
            return "memory://x"

    monkeypatch.setattr(svc, "_parse", parse)
    monkeypatch.setattr(svc, "_jev_doc_type_meta", staticmethod(meta))
    monkeypatch.setattr(mod, "DocumentStore", Store)
    return seen


def test_transaction_released_before_parse_store_and_llm(db, monkeypatch):
    seen = _spy(monkeypatch, db)
    body = ("Informe de prueba " + uuid4().hex + " ") * 10
    result = DocumentIngestionService().ingest_bytes(
        db, ticker="MSFT", title="t", content=body.encode(), filename="a.txt", source_type=SOURCE_TYPE,
    )
    assert result["status"] != "duplicate"
    assert seen == {"parse": False, "store": False, "jev": False}
    assert db.scalar(select(Document).where(Document.source_type == SOURCE_TYPE)) is not None
