"""A failed worker session can only update its own queued source."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core import database
from app.models.knowledge_rag import KnowledgeRagSource
from app.workers import knowledge_rag_actors as actors


@pytest.mark.parametrize(
    ("job_tenant", "initial_status", "expected"),
    [(1, "queued", "failed"), (2, "queued", "queued"), (None, "queued", "queued"),
     (True, "queued", "queued"), (1, "indexed", "indexed"), (1, "processing", "processing")],
)
def test_session_failure_is_scoped_and_preserves_current_state(monkeypatch, job_tenant, initial_status, expected):
    engine = create_engine("sqlite:///:memory:")
    database.Base.metadata.create_all(engine, tables=[KnowledgeRagSource.__table__])
    monkeypatch.setattr(database, "SessionLocal", lambda: Session(engine))

    def cannot_open(*args):
        raise ValueError("internal DB details")

    monkeypatch.setattr(actors, "_session", cannot_open)
    with Session(engine) as db:
        db.add(KnowledgeRagSource(
            id=7, tenant_id=1, sha256="a" * 64, title="Carta", source_uri="app://sample",
            filename="local.txt", language="es", doc_type="letter", corpus="evergreen",
            rights="private_use", status=initial_status,
        ))
        db.commit()
    assert actors.ingest_knowledge_source.fn(7, tenant_id=job_tenant)["status"] == "error"
    with Session(engine) as db:
        row = db.get(KnowledgeRagSource, 7)
        assert row.status == expected
        assert row.error == ("Ingestion session unavailable" if expected == "failed" else None)
