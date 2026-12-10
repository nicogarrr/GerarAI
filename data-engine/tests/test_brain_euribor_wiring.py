"""Cableado del Cerebro: «¿a cuánto está el euríbor?» llega a su herramienta.

Mismo patrón que el pin de dividendos por empresa: la pregunta real
atraviesa el despacho completo con el LLM caído y un stub de la
herramienta; si el bloque de chat_service desaparece, el stub no se
invoca y la ruta normal no produce ese ``llm_trace``.
"""

import asyncio

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Company
from app.models.entities import Base
from app.schemas import ChatResponse
from app.services import brain_euribor_tool
from app.services.chat_service import ChatService

QUESTION = "¿A cuánto está el euríbor?"


class _LLMCaido:
    name = "caido"

    async def complete(self, request):
        raise RuntimeError("proveedor caido")


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        session.add(
            Company(
                ticker="AAPL",
                name="Apple",
                exchange="NASDAQ",
                currency="USD",
                company_type="operating",
                valuation_model="unassigned",
            )
        )
        session.commit()
        yield session


def test_pregunta_euribor_llega_a_la_herramienta(db, monkeypatch):
    async def _stub(question):
        return ChatResponse(
            answer="stub-euribor",
            sources=[],
            model="deterministic",
            prompt_version="brain-euribor-v1",
            confidence=0.9,
            llm_trace={"path": "euribor_live", "provider_calls": 0, "generated": False},
        )

    monkeypatch.setattr(brain_euribor_tool, "answer_euribor_question", _stub)
    response = asyncio.run(ChatService(_LLMCaido()).answer(db, QUESTION, "portfolio", None, use_jev=False))
    assert response.llm_trace["path"] == "euribor_live"
    assert response.llm_trace["provider_calls"] == 0
    assert response.model == "deterministic"
    assert response.answer == "stub-euribor"


def test_herramienta_rota_no_rompe_el_chat(db, monkeypatch):
    async def _rota(question):
        raise RuntimeError("herramienta rota en el test")

    monkeypatch.setattr(brain_euribor_tool, "answer_euribor_question", _rota)
    response = asyncio.run(ChatService(_LLMCaido()).answer(db, QUESTION, "portfolio", None, use_jev=False))
    assert response is not None
    assert "stub-euribor" not in response.answer
    assert response.llm_trace.get("path") != "euribor_live"
