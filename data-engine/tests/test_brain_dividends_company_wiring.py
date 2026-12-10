"""Cableado del Cerebro: «¿cuándo paga dividendo <empresa>?» llega a su herramienta.

Pin del hueco señalado por el auditor en #7536: los 33 tests de la
herramienta pinean su comportamiento, pero ninguno pineaba el cableado en
``chat_service.answer`` — un mutante que borrara el bloque pasaba todos
los tests. Aquí la pregunta real atraviesa el despacho completo y se
verifica que la respuesta es la de la herramienta de dividendos por
empresa (stub), con el LLM caído: si el bloque desaparece, el stub no se
invoca y la ruta normal no produce ese ``llm_trace``.
"""

import asyncio

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Company
from app.models.entities import Base
from app.schemas import ChatResponse
from app.services import brain_dividends_tool
from app.services.chat_service import ChatService

QUESTION = "¿Cuándo paga dividendo Apple?"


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


def _stub_response() -> ChatResponse:
    return ChatResponse(
        answer="stub-dividendo-empresa",
        sources=[],
        model="deterministic",
        prompt_version="brain-dividend-company-v1",
        confidence=0.9,
        llm_trace={"path": "dividend_company_live", "provider_calls": 0, "generated": False},
    )


def test_pregunta_dividendo_empresa_llega_a_la_herramienta(db, monkeypatch):
    async def _stub(db_, question):
        return _stub_response()

    monkeypatch.setattr(brain_dividends_tool, "answer_dividend_company_question", _stub)
    response = asyncio.run(ChatService(_LLMCaido()).answer(db, QUESTION, "portfolio", None, use_jev=False))
    assert response.llm_trace["path"] == "dividend_company_live"
    assert response.llm_trace["provider_calls"] == 0
    assert response.model == "deterministic"
    assert response.answer == "stub-dividendo-empresa"


def test_herramienta_rota_no_rompe_el_chat(db, monkeypatch):
    async def _rota(db_, question):
        raise RuntimeError("herramienta rota en el test")

    monkeypatch.setattr(brain_dividends_tool, "answer_dividend_company_question", _rota)
    # La excepción se traga en el cableado y la ruta normal sigue (con el
    # LLM caído responde el fallback de síntesis): no se propaga la
    # avería de la herramienta ni sale su respuesta.
    response = asyncio.run(ChatService(_LLMCaido()).answer(db, QUESTION, "portfolio", None, use_jev=False))
    assert response is not None
    assert "stub-dividendo-empresa" not in response.answer
    assert response.llm_trace.get("path") != "dividend_company_live"
