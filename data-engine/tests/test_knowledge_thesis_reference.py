"""Fuente de la tesis en el lector: dos inquilinos y proveedor local no disponible."""

import asyncio
from datetime import date

from sqlalchemy import delete

from app.api.routes.knowledge import document_chunks
from app.models import KnowledgeChunk, KnowledgeDocument
from app.services.knowledge_chat import ask_library
from app.services.knowledge_library_service import KnowledgeLibraryService
from app.services.rag import RAGIndex
from tests.test_knowledge_chat import Provider, setup_library


def _memo(db, tenant, version, content):
    doc = KnowledgeDocument(
        tenant_id=tenant, title=f"Tesis POOL v{version} (publicada)", author="GerarAI",
        document_type="own_thesis", ticker="POOL", status="ready", publication_date=date(2026, 9, 3),
        metadata_={"auto": "thesis", "ticker": "POOL", "thesis_version_id": 67 + version, "thesis_version": version},
    )
    db.add(doc)
    db.flush()
    chunk = KnowledgeChunk(tenant_id=tenant, knowledge_document_id=doc.id, chunk_index=0, content=content)
    db.add(chunk)
    db.flush()
    return doc.id, chunk.id


def _ask(db, doc_id, provider, ticker="POOL"):
    return asyncio.run(ask_library(
        db, "repurchases", scope="library", ticker=ticker, document_id=doc_id, provider=provider,
    ))


def test_private_memo_returns_one_sql_citation_with_exact_version_when_synthesis_fails(monkeypatch):
    with setup_library() as db:
        db.info.clear()
        own, chunk = _memo(db, 1, 4, "Repurchases may dilute returns.")
        other, foreign = _memo(db, 2, 5, "Repurchases PRIVATE")
        db.commit()
        db.info["tenant_id"] = 1
        monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "1")
        monkeypatch.setattr(RAGIndex, "search", lambda *a, **k: [
            {"entity_id": key, "text": "never trust this"} for key in (foreign, chunk, chunk)
        ])
        provider = Provider(fail=True)
        result = _ask(db, own, provider)
        assert provider.request is not None
        assert result["status"] == "fragmentos" and len(result["answers"]) == 1
        assert result["answers"][0]["text"] is None
        cite = result["answers"][0]["citation"]
        assert cite["document_id"] == own and cite["thesis_version_id"] == 71
        assert cite["chunk_id"] == chunk and cite["chunk_index"] == 0
        assert cite["publication_date"] == "2026-09-03" and cite["document_type"] == "own_thesis"
        assert cite["quote"] == "Repurchases may dilute returns."
        assert "PRIVATE" not in str(provider.request)
        doc = KnowledgeLibraryService.get_document(db, own)
        assert doc["metadata"]["thesis_version_id"] == cite["thesis_version_id"] and not doc["shared"]
        row, = document_chunks(own, limit=1, offset=cite["chunk_index"], db=db)
        assert row["id"] == chunk and row["content"] == cite["quote"]
        assert KnowledgeLibraryService.get_document(db, other) is None


def test_deleted_memo_or_foreign_memo_never_falls_back_to_replacement_or_other_tenant(monkeypatch):
    with setup_library() as db:
        db.info.clear()
        old, cid = _memo(db, 1, 4, "Repurchases removed")
        other, _ = _memo(db, 2, 4, "Repurchases PRIVATE")
        current, _ = _memo(db, 1, 5, "Repurchases replacement")
        db.commit()
        db.info["tenant_id"] = 1
        monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "0")
        monkeypatch.setattr(RAGIndex, "search", lambda *a, **k: [])
        db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.id == cid))
        db.commit()
        provider = Provider(fail=True)
        empty = _ask(db, 99999, provider)
        assert empty["status"] == "sin_datos"
        assert _ask(db, other, provider) == _ask(db, old, provider) == empty
        assert _ask(db, current, provider, ticker="OTHER") == empty
        assert provider.request is None
        assert document_chunks(old, limit=1, offset=0, db=db) == []
        assert _ask(db, current, provider)["answers"][0]["citation"]["thesis_version_id"] == 72
