"""Cableado del Cerebro: pines de las rutas de calendario de dividendos y
resultados por empresa.

Mismo patrón que los pines de rutas en vivo: la pregunta real atraviesa
el despacho completo con el LLM caído y un stub de la herramienta; si el
bloque de chat_service desaparece, el stub no se invoca y la ruta normal
no produce ese ``llm_trace``.
"""

import asyncio

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Company
from app.models.entities import Base
from app.schemas import ChatResponse
from app.services import brain_dividends_tool, brain_earnings_tool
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


def _stub_factory(path: str):
    async def _stub(*args):
        return ChatResponse(
            answer=f"stub-{path}",
            sources=[],
            model="deterministic",
            prompt_version="stub-v1",
            confidence=0.9,
            llm_trace={"path": path, "provider_calls": 0, "generated": False},
        )

    return _stub


def test_pregunta_dividendos_calendario_llega_a_la_herramienta(db, monkeypatch):
    monkeypatch.setattr(
        brain_dividends_tool, "answer_dividend_calendar_question", _stub_factory("dividend_calendar_live")
    )
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(
            db, "¿Qué dividendos hay esta semana?", "portfolio", None, use_jev=False
        )
    )
    assert response.llm_trace["path"] == "dividend_calendar_live"
    assert response.answer == "stub-dividend_calendar_live"


def test_pregunta_resultados_empresa_llega_a_la_herramienta(db, monkeypatch):
    monkeypatch.setattr(
        brain_earnings_tool, "answer_earnings_company_question", _stub_factory("earnings_company_live")
    )
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(
            db, "¿Cuándo presenta resultados Apple?", "portfolio", None, use_jev=False
        )
    )
    assert response.llm_trace["path"] == "earnings_company_live"
    assert response.answer == "stub-earnings_company_live"
