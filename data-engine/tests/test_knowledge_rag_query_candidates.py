"""La ruta /query pasa la ventana de candidatos configurada a search_knowledge.

Regresion: la ventana estaba fija en 40 (default de search_knowledge) y el
reranker no veia aciertos mas abajo en la fusion (medido: hit@6 21/38 con 40
vs 26/38 con 100 en el dataset piloto). Estos tests fallan si la ruta deja
de pasar el setting o si el default baja de 100.
"""

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes import knowledge_rag as route_module
from app.core.config import Settings
from app.core.database import Base, get_db
from app.services.knowledge_rag.retrieval import SearchResult


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session = Session(engine)
    session.info.update(tenant_id=1, user_id="test-reader")
    yield session
    session.close()


def _client(
    db,
    monkeypatch,
    tmp_path: Path,
    candidates: int,
    *,
    min_dense_score: float = 0.12,
    min_rerank_score: float | None = None,
    reranker_model: str = "",
) -> tuple[TestClient, dict]:
    settings = Settings(
        _env_file=None,
        knowledge_rag_enabled=True,
        knowledge_rag_query_operator_token=SecretStr("q" * 32),
        knowledge_rag_query_translation=False,
        knowledge_rag_inbox_dir=tmp_path,
        knowledge_rag_min_free_gb=0.0,
        knowledge_rag_candidates=candidates,
        knowledge_rag_min_dense_score=min_dense_score,
        knowledge_rag_min_rerank_score=min_rerank_score,
        knowledge_rag_reranker_model=reranker_model,
    )
    monkeypatch.setattr(route_module, "get_settings", lambda: settings)
    monkeypatch.setattr("app.services.knowledge_rag.runtime.get_settings", lambda: settings)
    # This fixture verifies route parameters, not infrastructure startup.
    # Do not contact Qdrant or load a reranking or embedding model.
    monkeypatch.setattr("app.services.knowledge_rag.runtime.make_store", lambda _: object())
    monkeypatch.setattr("app.services.knowledge_rag.runtime.make_embedder", lambda _: object())
    monkeypatch.setattr(
        "app.services.knowledge_rag.runtime.make_postprocessors",
        lambda cfg, _top_n: [object()] if cfg.knowledge_rag_reranker_model else [],
    )
    captured: dict = {}

    def fake_search(query, **kwargs):
        captured.update(kwargs)
        return SearchResult(query=query, citations=[], context="")

    monkeypatch.setattr(route_module, "search_knowledge", fake_search)
    app = FastAPI()
    app.include_router(route_module.router, prefix="/api/knowledge-rag")

    def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    return TestClient(app, headers={"X-Knowledge-Query-Token": "q" * 32}), captured


@pytest.mark.parametrize(
    "configured,supplied,principal",
    [("", "", "reader"), ("q" * 31, "q" * 31, "reader"), ("q" * 32, "", "reader"),
     ("q" * 32, "i" * 32, "reader"), ("i" * 32, "i" * 32, "reader"), ("q" * 32, "q" * 32, None)],
)
def test_direct_query_requires_its_own_operator_credential(configured, supplied, principal):
    settings = Settings(
        _env_file=None, knowledge_rag_query_operator_token=SecretStr(configured),
        knowledge_rag_ingest_operator_token=SecretStr("i" * 32),
    )
    db = SimpleNamespace(info={"tenant_id": 1, "user_id": principal})
    request = SimpleNamespace(headers={"X-Knowledge-Query-Token": supplied})
    with pytest.raises(HTTPException) as exc:
        route_module._require_query_operator(db, request, settings)
    assert exc.value.status_code == 403
    assert exc.value.detail == "Consulta técnica reservada a operación"


def test_route_passes_configured_candidates(db, monkeypatch, tmp_path) -> None:
    client, captured = _client(db, monkeypatch, tmp_path, candidates=77)
    res = client.post("/api/knowledge-rag/query", json={"query": "margen de seguridad"})
    assert res.status_code == 200
    assert res.json()["abstain"] is True
    assert captured["candidates"] == 77
    assert captured["tenant_id"] == 1


def test_default_candidates_is_100() -> None:
    assert Settings(_env_file=None).knowledge_rag_candidates == 100


def test_route_passes_configured_abstention_thresholds(db, monkeypatch, tmp_path) -> None:
    client, captured = _client(
        db,
        monkeypatch,
        tmp_path,
        candidates=100,
        min_dense_score=0.55,
        min_rerank_score=0.25,
        # El umbral de rerank solo se aplica con modelo de reranker
        # (sin modelo la ruta lo salta: ver test_route_skips_rerank_gate_without_model).
        reranker_model="cross-encoder/test",
    )
    res = client.post("/api/knowledge-rag/query", json={"query": "margen de seguridad"})
    assert res.status_code == 200
    assert captured["min_dense_score"] == 0.55
    assert captured["min_rerank_score"] == 0.25
    assert len(captured["postprocessors"]) == 1


def test_route_skips_rerank_gate_without_model(db, monkeypatch, tmp_path) -> None:
    """Regresion: umbral de rerank sin modelo rechazaba TODOS los candidatos.

    En produccion el compose fija KNOWLEDGE_RAG_MIN_RERANK_SCORE=-0.0 con
    KNOWLEDGE_RAG_RERANKER_MODEL vacio; sin modelo no hay postprocessor de
    rerank y ningun nodo recibe rerank_score, asi que el gate de
    search_knowledge abstendria siempre. La ruta debe saltar el gate
    (pasar None) y avisar con warning + nota en la respuesta.
    """
    client, captured = _client(
        db,
        monkeypatch,
        tmp_path,
        candidates=100,
        min_rerank_score=0.0,
    )
    res = client.post("/api/knowledge-rag/query", json={"query": "margen de seguridad"})
    assert res.status_code == 200
    assert captured["min_rerank_score"] is None
    assert any("rerank threshold skipped" in n for n in res.json()["notes"])


def test_default_rerank_threshold_is_disabled() -> None:
    settings = Settings(_env_file=None)
    assert settings.knowledge_rag_min_dense_score == 0.12
    assert settings.knowledge_rag_min_rerank_score is None


@pytest.mark.parametrize("min_rerank_score", [None, 2.0])
def test_query_refuses_disabled_relevance_before_search(db, monkeypatch, tmp_path, min_rerank_score):
    client, captured = _client(
        db, monkeypatch, tmp_path, candidates=100, min_dense_score=-0.12,
        min_rerank_score=min_rerank_score,
    )
    response = client.post("/api/knowledge-rag/query", json={"query": "question"})
    assert response.status_code == 503
    assert "no active relevance gate" in response.json()["detail"]
    assert captured == {}


def test_unified_refuses_ungated_v2_and_keeps_fallback(monkeypatch):
    from app.core import config
    from app.services.knowledge_rag import runtime
    from app.services.unified_retrieval import RetrievedPassage, retrieve_unified

    settings = Settings(
        _env_file=None, knowledge_rag_enabled=True, knowledge_rag_min_dense_score=-0.12,
        knowledge_rag_min_rerank_score=2, knowledge_rag_reranker_model="",
    )
    monkeypatch.setattr(config, "get_settings", lambda: settings)

    def unexpected_store(*args):
        pytest.fail("v2 touched the index before verifying relevance configuration")

    monkeypatch.setattr(runtime, "make_store", unexpected_store)
    result = retrieve_unified(
        "query", db=object(), tenant_id=1, include_lexical=False,
        legacy_search=lambda *args: [RetrievedPassage(origin="legacy_vector", text="fallback")],
    )
    assert result.degraded == ["knowledge_rag_v2"]
    assert result.origins == ["legacy_vector"]
    assert any("no active relevance gate" in note for note in result.notes)


def test_query_can_use_a_reranker_as_the_only_gate(db, monkeypatch, tmp_path):
    client, captured = _client(
        db, monkeypatch, tmp_path, candidates=100, min_dense_score=-0.12,
        min_rerank_score=2.0, reranker_model="cross-encoder/test",
    )
    assert client.post("/api/knowledge-rag/query", json={"query": "question"}).status_code == 200
    assert captured["min_dense_score"] <= 0
    assert captured["min_rerank_score"] == 2.0
