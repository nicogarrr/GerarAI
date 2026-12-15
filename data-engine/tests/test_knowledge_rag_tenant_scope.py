"""Tenant-scope invariants for the v2 retrieval boundary."""

from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import knowledge_rag
from app.core.database import get_db
from app.services.knowledge_rag.retrieval import search_knowledge
from app.services.knowledge_rag.store import SearchFilters, build_filter

if TYPE_CHECKING:
    from app.services.knowledge_rag.embedding import Embedder
    from app.services.knowledge_rag.store import KnowledgeStore


@pytest.mark.parametrize("tenant_id", [None, 0, -1, True, "1"])
def test_private_filter_requires_positive_tenant(tenant_id):
    with pytest.raises(ValueError, match="tenant_id"):
        build_filter(cast(int | None, tenant_id), SearchFilters())


@pytest.mark.parametrize("path,body", [
    ("/sources", None), ("/sources/1", None), ("/query", {"query": "margen de seguridad"}),
])
def test_http_reads_reject_missing_tenant_before_dependencies(path, body, monkeypatch):
    class SessionProbe(SimpleNamespace):
        def __getattr__(self, name):
            pytest.fail(f"Missing tenant must be rejected before accessing session.{name}")

    app = FastAPI()
    app.include_router(knowledge_rag.router)
    app.dependency_overrides[get_db] = lambda: SessionProbe(info={})
    monkeypatch.setattr(knowledge_rag, "_enabled", lambda: None)
    client = TestClient(app)
    response = client.get(path) if body is None else client.post(path, json=body)
    assert response.status_code == 401


def test_search_scope_is_required_even_when_relevance_would_abstain():
    with pytest.raises(ValueError, match="tenant_id"):
        search_knowledge(
            "margen de seguridad", tenant_id=None, store=cast("KnowledgeStore", None),
            embedder=cast("Embedder", None), resolve_parents=lambda _: {},
            min_dense_score=-0.12, min_rerank_score=None,
        )
