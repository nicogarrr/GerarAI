"""CBR-04: a partial search must not look complete after SQL fallback or synthesis."""

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes import research_assistant
from app.core.database import get_db
from app.models import Company, Document, FinancialFact
from app.models.entities import Base
from app.schemas import ChatResponse
from app.services import chat_service
from app.services import unified_retrieval as unified
from app.services.chat_service import _attach_retrieval_diagnostics
from app.services.chat_synthesis_service import ChatSynthesisService
from app.services.knowledge_rag import runtime
from app.services.knowledge_rag.retrieval import search_knowledge
from app.services.library_context import retrieve_library_context
from tests.knowledge_rag_helpers import FakeEmbedder
from tests.test_knowledge_rag_refill import _resolver, _Store


def _offline(*args, **kwargs):
    raise ConnectionError("private-downstream-detail")


def _synthetic_index(monkeypatch, get_collection):
    settings = SimpleNamespace(
        knowledge_rag_enabled=True, knowledge_rag_min_dense_score=0.1, retrieval_diagnostics_enabled=False,
        knowledge_rag_collection="fixture", knowledge_rag_query_translation=False,
    )
    store = SimpleNamespace(client=SimpleNamespace(get_collection=get_collection))
    monkeypatch.setattr("app.core.config.get_settings", lambda: settings)
    monkeypatch.setattr(runtime, "make_store", lambda _: store)
    monkeypatch.setattr(runtime, "ensure_search_capacity", lambda _: None)
    return settings


@pytest.mark.parametrize("lookup", [_offline, lambda _: SimpleNamespace(points_count=0)])
def test_enabled_but_unavailable_index_is_not_a_kill_switch(monkeypatch, lookup):
    _synthetic_index(monkeypatch, lookup)
    result = unified.retrieve_unified(
        "Repurchases", tenant_id=1, db=object(), legacy_search=lambda *_: [],
        lexical_search=lambda *_: [unified.RetrievedPassage(origin="lexical", text="SQL excerpt")],
    )
    assert result.origins == ["lexical"]
    assert result.degraded == ["knowledge_rag_v2"]
    assert not result.abstained_legs
    assert "private-downstream-detail" not in repr(result.notes)


@pytest.mark.parametrize("leg", ["dense", "sparse"])
def test_partial_vector_search_survives_the_whole_diagnostics_chain(monkeypatch, leg, caplog):
    store = _Store(3)
    monkeypatch.setattr(store, f"search_{leg}", _offline)
    result = search_knowledge(
        "Repurchases", tenant_id=1, store=store, embedder=FakeEmbedder(),
        resolve_parents=_resolver({"p0"}, []), top_k=2, min_dense_score=0.1,
    )
    _synthetic_index(monkeypatch, lambda _: SimpleNamespace(points_count=3))
    monkeypatch.setattr(unified, "_run_v2_with_deadline", lambda *a, **k: result)
    monkeypatch.setattr(unified, "_default_legacy_search", lambda *a, **k: [])
    diagnostics = {}
    rows = retrieve_library_context(SimpleNamespace(info={"tenant_id": 1}), "Repurchases", diagnostics=diagnostics)
    baseline = ChatResponse(answer="Respuesta", sources=[])
    _attach_retrieval_diagnostics(baseline, diagnostics)
    final = ChatSynthesisService._general_fallback(baseline, reason="quota", question="Repurchases")
    assert final.llm_trace["retrieval_degraded"] == [f"knowledge_rag_v2_{leg}_unavailable"]
    assert f"{leg}_unavailable:ConnectionError" in final.llm_trace["retrieval_notes"]
    assert "private-downstream-detail" not in repr(final.llm_trace)
    assert "private-downstream-detail" not in caplog.text
    assert [risk.kind for risk in final.risks].count("retrieval_degraded") == 1
    if leg == "sparse":
        assert len(rows) == 2  # verified dense citations remain usable
        assert final.llm_trace["retrieval_dropped_unverified"] == 1
    else:
        assert rows == []  # dense floor must still hold


def test_trace_keeps_notes_and_drop_count_without_inventing_an_outage():
    response = ChatResponse(answer="Respuesta", sources=[], llm_trace={"path": "existing"})
    _attach_retrieval_diagnostics(response, {"notes": ["kill-switch"], "dropped_unverified": 2})
    assert response.llm_trace["path"] == "existing"
    assert ChatSynthesisService._retrieval_trace(response) == {
        "retrieval_notes": ["kill-switch"], "retrieval_dropped_unverified": 2,
    }
    assert not response.risks


@pytest.mark.parametrize("with_fact", [True, False])
def test_guide_shows_the_gap_with_or_without_sql_evidence(monkeypatch, with_fact):
    async def no_model(_db, _payload, baseline):
        return baseline

    monkeypatch.setattr(research_assistant, "synthesize", no_model)
    monkeypatch.setattr(unified, "retrieve_unified", _offline)
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    app = FastAPI()
    app.include_router(research_assistant.router, prefix="/api/research")
    with Session(engine) as db, TestClient(app) as client:
        db.info["tenant_id"] = 1
        app.dependency_overrides[get_db] = lambda: db
        company = Company(ticker="XYZ", name="Example", exchange="NYSE", currency="USD",
                          company_type="operating", valuation_model="standard_dcf")
        db.add(company)
        db.flush()
        if with_fact:
            doc = Document(tenant_id=1, company_id=company.id, title="Annual filing",
                           source_type="company_ir", source_url="https://example.test/filing")
            db.add(doc)
            db.flush()
            db.add(FinancialFact(tenant_id=1, company_id=company.id, metric="revenue", value=100,
                                 unit="USD", period="FY2025", fiscal_year=2025, source_id=doc.id,
                                 source_type="company_ir", is_reported=True))
        db.commit()
        response = client.post("/api/research/assistant", json={
            "mode": "guide", "ticker": "XYZ", "question": "¿Cuáles son los ingresos?",
        })
        assert response.status_code == 200
        data = response.json()
        assert bool(data["citations"]) is with_fact
        assert any("búsqueda documental" in note for note in data["missing_data"])
        assert "private-downstream-detail" not in response.text
        assert data["writeback"] is False
    engine.dispose()


def test_omitted_rerank_gate_is_visible_without_rejecting_a_valid_dense_hit(monkeypatch):
    settings = _synthetic_index(monkeypatch, lambda _: SimpleNamespace(points_count=3))
    settings.knowledge_rag_min_rerank_score = 2.0
    settings.knowledge_rag_reranker_model = ""
    result = search_knowledge(
        "Repurchases", tenant_id=1, store=_Store(1), embedder=FakeEmbedder(),
        resolve_parents=_resolver(set(), []), top_k=1, min_dense_score=0.1,
    )
    monkeypatch.setattr(unified, "_run_v2_with_deadline", lambda *a, **k: result)
    actual = unified.retrieve_unified(
        "Repurchases", tenant_id=1, db=object(), legacy_search=lambda *_: [], include_lexical=False,
    )
    assert actual.degraded == ["knowledge_rag_v2_rerank_unavailable"]
    assert any("rerank threshold skipped" in note for note in actual.notes)
    assert len(actual.passages) == 1
    assert actual.passages[0].verified


def test_abstention_is_not_an_outage_and_survives_synthesis(monkeypatch):
    monkeypatch.setattr("app.core.i18n.current_language", lambda: "en")
    response = ChatResponse(answer="Backup", sources=[])
    diagnostics = {"degraded": ["knowledge_rag_v2_abstained"], "abstained": ["knowledge_rag_v2"]}
    _attach_retrieval_diagnostics(response, diagnostics)
    assert "No library passages" in response.risks[0].detail
    assert "Partial search" not in response.risks[0].detail
    final = ChatSynthesisService._general_fallback(response, reason="quota", question="Repurchases")
    assert final.llm_trace["retrieval_abstained"] == ["knowledge_rag_v2"]


@pytest.mark.parametrize("enabled,error", [(False, False), (True, False), (True, True)])
def test_company_chat_distinguishes_disabled_empty_and_failed(monkeypatch, enabled, error):
    calls = []

    def search(_self, _query, **kwargs):
        calls.append(kwargs)
        if error and kwargs.get("raise_on_error"):
            _offline()
        return []

    env = chat_service.os.getenv
    monkeypatch.setattr(chat_service, "os", SimpleNamespace(
        getenv=lambda key, *a: str(int(enabled)) if key == "CAVAAI_ENABLE_VECTOR_CHAT" else env(key, *a)
    ))
    monkeypatch.setattr("app.services.rag.RAGIndex.search", search)
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.info["tenant_id"] = 1
        db.add(Company(ticker="XYZ", name="Example", exchange="NYSE", currency="USD",
                       company_type="operating", valuation_model="standard_dcf"))
        db.commit()
        response = chat_service.ChatService()._deterministic_answer(db, "revenue", "company", "XYZ")
        assert bool(calls) is enabled
        assert response.llm_trace.get("retrieval_degraded", []) == (["company_documents"] if error else [])
        assert any(risk.kind == "retrieval_degraded" for risk in response.risks) is error
        assert "private-downstream-detail" not in repr(response.llm_trace)
    engine.dispose()

