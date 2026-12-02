"""Backfill de ``public_shared`` en payloads Qdrant ya existentes (sin re-embeder)."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import KnowledgeChunk, KnowledgeDocument, Tenant
from app.models.entities import Base
from app.models.knowledge_rag import KnowledgeRagSource
from scripts.backfill_qdrant_public_shared import backfill_public_shared


class _FakeQdrant:
    def __init__(self) -> None:
        self.calls = []

    def set_payload(self, **kwargs):
        self.calls.append(kwargs)


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    db.add_all([Tenant(id=1, external_id="owner"), Tenant(id=2, external_id="reader")])
    db.add_all([
        KnowledgeDocument(
            id=1, tenant_id=1, title="Carta publica", document_type="fund_letter",
            status="ready", metadata_={"public": True, "public_license": "cc-by"},
        ),
        KnowledgeDocument(
            id=2, tenant_id=1, title="Libro privado", document_type="book",
            status="ready", metadata_={"visibility": "tenant_private"},
        ),
        KnowledgeDocument(
            id=3, tenant_id=2, title="Tesis propia", document_type="own_thesis",
            status="ready", metadata_={"public": True, "public_license": "cc-by"},
        ),
    ])
    db.add_all([
        KnowledgeChunk(id=101, tenant_id=1, knowledge_document_id=1, chunk_index=0, content="publica"),
        KnowledgeChunk(id=102, tenant_id=1, knowledge_document_id=2, chunk_index=0, content="privada"),
        KnowledgeChunk(id=103, tenant_id=2, knowledge_document_id=3, chunk_index=0, content="tesis"),
    ])
    db.add_all([
        KnowledgeRagSource(
            id=10, tenant_id=1, sha256="a" * 64, title="Fuente publica",
            source_uri="https://example.test/10", filename="10.pdf", language="es",
            doc_type="letter", corpus="evergreen", rights="public_domain",
            status="indexed", warnings=[],
        ),
        KnowledgeRagSource(
            id=11, tenant_id=1, sha256="b" * 64, title="Fuente licenciada",
            source_uri="https://example.test/11", filename="11.pdf", language="es",
            doc_type="letter", corpus="evergreen", rights="owner_licensed",
            status="indexed", warnings=[],
        ),
    ])
    db.commit()
    return db


def test_dry_run_cuenta_sin_escribir():
    db = _db()
    client = _FakeQdrant()
    result = backfill_public_shared(
        db, client, rag_collection="rag", knowledge_rag_collection="knowledge", apply=False,
    )
    assert result["documents"] == 3 and result["documents_public"] == 1
    assert result["sources"] == 2 and result["sources_public"] == 1
    assert client.calls == []


def test_apply_fija_true_y_false_en_ambas_colecciones():
    db = _db()
    client = _FakeQdrant()
    result = backfill_public_shared(
        db, client, rag_collection="rag", knowledge_rag_collection="knowledge", apply=True,
    )
    assert result["applied"] is True
    assert len(client.calls) == 4
    rag_public = next(
        c for c in client.calls
        if c["collection_name"] == "rag" and c["payload"]["public_shared"] is True
    )
    rag_private = next(
        c for c in client.calls
        if c["collection_name"] == "rag" and c["payload"]["public_shared"] is False
    )
    source_public = next(
        c for c in client.calls
        if c["collection_name"] == "knowledge" and c["payload"]["public_shared"] is True
    )
    source_private = next(
        c for c in client.calls
        if c["collection_name"] == "knowledge" and c["payload"]["public_shared"] is False
    )
    assert rag_public["points"].must[0].match.any == [1]
    assert rag_private["points"].must[0].match.any == [2, 3]
    assert {c.key for c in rag_public["points"].must} == {
        "knowledge_document_id", "entity_type",
    }
    assert source_public["points"].must[0].match.any == [10]
    assert source_private["points"].must[0].match.any == [11]


def test_main_crea_qdrant_client_con_timeout_120(monkeypatch, capsys):
    """main() cablea Qdrant con la URL de settings y timeout=120."""
    import json

    import qdrant_client

    from app.core.config import get_settings
    from app.core.database import init_db
    from scripts.backfill_qdrant_public_shared import main

    captured: dict = {}

    class FakeClient:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(qdrant_client, "QdrantClient", FakeClient)
    init_db()
    assert main([]) == 0
    assert captured["timeout"] == 120
    assert captured["url"] == get_settings().qdrant_url
    out = json.loads(capsys.readouterr().out)
    assert out["applied"] is False
