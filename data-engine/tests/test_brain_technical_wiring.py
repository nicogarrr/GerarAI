"""Cableado del Cerebro: la pregunta técnica llega a la herramienta técnica.

La pregunta es la real que Nico hizo en prod y que entonces no tenía datos:
«Como ves la composicion del grafico de asts bullish o bearish?». Con el
cableado, el despacho la entrega a answer_technical_question y la respuesta
es la lectura determinista de los cierres guardados. Una pregunta de
concepto («¿qué es el RSI?») NO se la queda esta herramienta.
"""

import asyncio
from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Company, MarketPrice
from app.models.entities import Base
from app.services.chat_service import ChatService

NICO_QUESTION = "Como ves la composicion del grafico de asts bullish o bearish?"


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
        asts = Company(
            ticker="ASTS",
            name="AST SpaceMobile",
            exchange="NASDAQ",
            currency="USD",
            company_type="operating",
            valuation_model="unassigned",
        )
        session.add(asts)
        session.flush()
        last = date(2026, 12, 8)
        for index in range(60):
            close = 100.0 + 0.5 * index
            session.add(
                MarketPrice(
                    company_id=asts.id,
                    date=last - timedelta(days=59 - index),
                    open=close,
                    high=close,
                    low=close,
                    close=close,
                    adj_close=None,
                    volume=1_000_000,
                    source="yfinance",
                    quote_currency="USD",
                )
            )
        session.commit()
        yield session


def test_pregunta_tecnica_de_nico_llega_a_la_herramienta_tecnica(db):
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, NICO_QUESTION, "portfolio", None, use_jev=False)
    )
    assert response.llm_trace["path"] == "technical"
    assert response.llm_trace["provider_calls"] == 0
    assert response.model == "deterministic"
    assert "lectura técnica al cierre del" in response.answer
    assert "ASTS" in response.answer
    assert "no una recomendación de inversión" in response.answer


def test_pregunta_de_concepto_no_la_coge_la_herramienta_tecnica(db):
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, "¿qué es el RSI?", "portfolio", None, use_jev=False)
    )
    assert response.llm_trace.get("path") != "technical"
    assert "lectura técnica al cierre del" not in response.answer


def test_pregunta_tecnica_usa_la_empresa_de_la_pagina(db):
    from app.schemas import ChatPageContext

    page = ChatPageContext(path="/research/ASTS", label="ASTS", ticker="ASTS")
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(
            db, "¿cómo ves el gráfico, bullish o bearish?", "portfolio", None, use_jev=False, page=page
        )
    )
    assert response.llm_trace["path"] == "technical"
    assert "ASTS" in response.answer
    assert response.context["ticker"] == "ASTS"


def test_herramienta_tecnica_rota_no_rompe_el_chat(db, monkeypatch):
    from app.services import brain_technical_tools

    def _boom(*args, **kwargs):
        raise RuntimeError("herramienta rota")

    monkeypatch.setattr(brain_technical_tools, "answer_technical_question", _boom)
    rollbacks = []
    monkeypatch.setattr(db, "rollback", lambda: rollbacks.append(1))
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, NICO_QUESTION, "portfolio", None, use_jev=False)
    )
    assert response is not None
    assert response.llm_trace.get("path") != "technical"
    assert "lectura técnica al cierre del" not in response.answer
    assert rollbacks == [1]  # la sesión queda limpia tras el fallo
