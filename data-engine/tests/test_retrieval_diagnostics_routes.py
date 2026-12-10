"""Three real HTTP handlers, isolated database and injected model/results."""
import logging

import pytest

import main
from app.core.database import init_db
from app.schemas import ChatResponse
from app.services import retrieval_diagnostics
from tests.auth_helpers import csrf_client


@pytest.mark.parametrize("enabled", [False, True])
def test_diagnostics_three_surfaces_do_not_change_responses_or_log_content(monkeypatch, caplog, enabled):
    init_db()
    client = csrf_client(main.app)
    question = "Private synthetic question used only for log redaction"
    answer = "Private synthetic response used only for log redaction"
    monkeypatch.setattr(retrieval_diagnostics, "_enabled", lambda: enabled)
    caplog.set_level(logging.INFO, logger=retrieval_diagnostics.logger.name)

    async def brain(_self, _db, *_args, **_kwargs):
        return ChatResponse(answer=answer, sources=[], model="deterministic")

    def guide(_db, _payload):
        return {"mode": "guide", "status": "insufficient_data", "answer": answer,
                "sections": [], "citations": [], "missing_data": [], "suggested_next_steps": [],
                "review_id": None}

    async def no_synthesis(_db, _payload, baseline, **_kwargs):
        return baseline

    async def library(_db, **_kwargs):
        return {"status": "fragmentos", "message": answer,
                "answers": [{"text": None, "citation": {"title": "Private title"}}]}

    monkeypatch.setattr("app.api.routes.chat.ChatService.answer", brain)
    monkeypatch.setattr("app.api.routes.chat.record_chat_event", lambda **_kwargs: None)
    monkeypatch.setattr("app.api.routes.research_assistant.answer", guide)
    monkeypatch.setattr("app.api.routes.research_assistant.synthesize", no_synthesis)
    monkeypatch.setattr("app.services.knowledge_chat.ask_library", library)

    with client:
        brain_response = client.post("/api/chat", json={"question": question})
        guide_response = client.post("/api/research/assistant", json={
            "question": question, "ticker": "TEST", "mode": "guide",
        })
        library_response = client.post("/api/knowledge/chat", json={"question": question})
    assert brain_response.status_code == guide_response.status_code == library_response.status_code == 200
    assert brain_response.json()["answer"] == guide_response.json()["answer"] == answer
    assert library_response.json()["message"] == answer
    records = [r.getMessage() for r in caplog.records if r.name == retrieval_diagnostics.logger.name]
    expected = [
        "retrieval_surface surface=brain outcome=no_sources selected=0",
        "retrieval_surface surface=guide outcome=abstained selected=0",
        "retrieval_surface surface=library outcome=fragments selected=1",
    ]
    assert records == (expected if enabled else [])
