"""Cableado del Cerebro: pines de integración de las rutas en vivo.

Mismo patrón que el pin de dividendos por empresa: cada pregunta real
atraviesa el despacho completo con el LLM caído y un stub de su
herramienta; si el bloque de chat_service desaparece, el stub no se
invoca y la ruta normal no produce ese ``llm_trace``. Cubre tipos
oficiales, calendario de resultados, IPOs y materias primas (dividendos
por empresa y euríbor tienen sus propios archivos de pin).
"""

import asyncio

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Company
from app.models.entities import Base
from app.schemas import ChatResponse
from app.services import (
    brain_commodities_tool,
    brain_earnings_tool,
    brain_ipo_tool,
    brain_policy_rates_tool,
)
from app.services.chat_service import ChatService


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


def _stub_response(path: str) -> ChatResponse:
    return ChatResponse(
        answer=f"stub-{path}",
        sources=[],
        model="deterministic",
        prompt_version="stub-v1",
        confidence=0.9,
        llm_trace={"path": path, "provider_calls": 0, "generated": False},
    )


def _stub_factory(path: str):
    async def _stub(*args):
        return _stub_response(path)

    return _stub


def test_pregunta_tipos_llega_a_la_herramienta(db, monkeypatch):
    monkeypatch.setattr(
        brain_policy_rates_tool, "answer_policy_rates_question", _stub_factory("policy_rates_live")
    )
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(
            db, "¿A cuánto están los tipos de interés?", "portfolio", None, use_jev=False
        )
    )
    assert response.llm_trace["path"] == "policy_rates_live"
    assert response.answer == "stub-policy_rates_live"


def test_pregunta_resultados_llega_a_la_herramienta(db, monkeypatch):
    monkeypatch.setattr(
        brain_earnings_tool, "answer_earnings_calendar_question", _stub_factory("earnings_calendar_live")
    )
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(
            db, "¿Qué resultados hay esta semana?", "portfolio", None, use_jev=False
        )
    )
    assert response.llm_trace["path"] == "earnings_calendar_live"
    assert response.answer == "stub-earnings_calendar_live"


def test_pregunta_ipos_llega_a_la_herramienta(db, monkeypatch):
    monkeypatch.setattr(brain_ipo_tool, "answer_ipo_calendar_question", _stub_factory("ipo_calendar_live"))
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, "¿Qué IPOs hay esta semana?", "portfolio", None, use_jev=False)
    )
    assert response.llm_trace["path"] == "ipo_calendar_live"
    assert response.answer == "stub-ipo_calendar_live"


def test_pregunta_oro_llega_a_la_herramienta(db, monkeypatch):
    monkeypatch.setattr(
        brain_commodities_tool, "answer_commodities_question", _stub_factory("commodities_live")
    )
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, "¿A cuánto está el oro?", "portfolio", None, use_jev=False)
    )
    assert response.llm_trace["path"] == "commodities_live"
    assert response.answer == "stub-commodities_live"
