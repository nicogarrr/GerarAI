"""CBR-01/02/05 (auditoria maestra 2026-12-15): RAG v2 seguro al encenderlo."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import SecretStr

from app.api.routes import knowledge_rag as rag_routes
from app.services.knowledge_rag.retrieval import search_knowledge
from app.workers import knowledge_rag_actors as actors


def _payload(path: str, rights: str = "public_domain"):
    return rag_routes.SourceCreate(
        path=path, title="T", source_uri="file:///x", language="es",
        doc_type="memo", rights=rights,
    )


def test_cbr01_ruta_reservada_de_otro_tenant_rechazada(monkeypatch):
    monkeypatch.setattr(rag_routes, "_enabled", lambda: SimpleNamespace(knowledge_rag_ingest_operator_token=SecretStr("a" * 32)))
    for path in ("theses/thesis-nvda-v1.md", "./propicks/run-1.txt", "strategy-lab/verdict-1.txt"):
        with pytest.raises(HTTPException) as exc:
            rag_routes.create_source(_payload(path), request=SimpleNamespace(headers={}), db=SimpleNamespace(info={}))
        assert exc.value.status_code == 403


def test_cbr01_derechos_los_deriva_el_servidor(monkeypatch, tmp_path):
    captured = {}
    source = SimpleNamespace(
        id=1, sha256="s", title="T", author=None, doc_type="memo", corpus="evergreen",
        language="es", rights="private_use", status="queued", extractor=None,
        parent_count=0, chunk_count=0, warnings=[], error=None, indexed_at=None,
    )
    settings = SimpleNamespace(
        knowledge_rag_inbox_dir=tmp_path, knowledge_rag_max_file_mb=10,
        knowledge_rag_min_free_gb=0, knowledge_rag_ingest_operator_token=SecretStr("a" * 32),
    )
    monkeypatch.setattr(rag_routes, "_enabled", lambda: settings)
    monkeypatch.setattr(rag_routes, "resolve_inbox_path", lambda root, *_args: root / "x.md")
    monkeypatch.setattr(rag_routes, "check_disk", lambda *a: None)

    def fake_register(db, *, path, relative_path, meta, tenant_id):
        captured["rights"] = meta.rights
        return SimpleNamespace(source=source, created=True)

    monkeypatch.setattr(rag_routes, "register_source", fake_register)
    monkeypatch.setattr(rag_routes, "_dispatch", lambda db, src: src)
    out = rag_routes.create_source(
        _payload("manual/x.md", rights="public_domain"),
        request=SimpleNamespace(headers={"X-Knowledge-Ingest-Token": "a" * 32}),
        db=SimpleNamespace(info={"tenant_id": 3, "user_id": "fixture-operator"}),
    )
    assert captured["rights"] == "private_use"  # nunca public_shared por payload
    assert out["rights"] == "private_use"


def test_cbr05_sin_gate_de_relevancia_abstiene():
    result = search_knowledge(
        "margen de seguridad", tenant_id=1, store=None, embedder=None,
        resolve_parents=lambda ids: {}, min_dense_score=-0.12, min_rerank_score=None,
    )
    assert result.citations == []
    assert any("relevance_gate_missing" in note for note in result.notes)


def test_cbr02_actor_con_user_none_usa_principal_de_servicio(monkeypatch):
    seen = {}

    class FakeDb:
        def close(self):
            pass

    def fake_session(tenant_id, user_id):
        seen["tenant_id"] = tenant_id
        seen["user_id"] = user_id
        return FakeDb()

    monkeypatch.setattr(actors, "_session", fake_session)
    monkeypatch.setattr(
        "app.services.knowledge_rag.jobs.run_ingest_job",
        lambda db, source_id, settings: {"status": "indexed", "source_id": source_id},
    )
    out = actors.ingest_knowledge_source.fn(9, tenant_id=7, user_id=None)
    assert seen == {"tenant_id": 7, "user_id": "service:tenant:7"}
    assert out["status"] == "indexed"
