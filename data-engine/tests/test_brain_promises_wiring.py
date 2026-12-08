"""Cableado del Cerebro: la pregunta de promesas llega a la herramienta de promesas.

La pregunta es la real del probing en prod («¿qué promesas ha hecho el CEO
de ASTS?»), que entonces caía a una respuesta genérica del LLM. Con el
cableado, el despacho la entrega a answer_promises_question y la respuesta
es la lectura determinista de las promesas guardadas; sin promesas, el
hueco se declara. Una herramienta rota no rompe el chat.
"""

import asyncio
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Company, ManagementPromise
from app.models.entities import Base
from app.services.chat_service import ChatService

NICO_QUESTION = "¿Qué promesas ha hecho el CEO de ASTS?"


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
                ticker="ASTS",
                name="AST SpaceMobile",
                exchange="NASDAQ",
                currency="USD",
                company_type="operating",
                valuation_model="unassigned",
            )
        )
        session.commit()
        yield session


def test_pregunta_promesas_llega_a_la_herramienta(db):
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, NICO_QUESTION, "portfolio", None, use_jev=False)
    )
    assert response.llm_trace["path"] == "promises"
    assert response.llm_trace["provider_calls"] == 0
    assert response.model == "deterministic"
    assert "todavía no tengo promesas de la directiva registradas" in response.answer


def test_pregunta_promesas_con_datos_responde_las_cifras(db):
    company = db.scalars(__import__("sqlalchemy").select(Company).where(Company.ticker == "ASTS")).one()
    db.add(
        ManagementPromise(
            tenant_id="tenant-test",
            company_id=company.id,
            promise="Lanzar cinco satélites",
            promise_date=date(2026, 11, 1),
            expected_period="2025",
            target_value=Decimal("5"),
            unit="satélites",
            status="met",
            evidence=[],
        )
    )
    db.commit()
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, NICO_QUESTION, "portfolio", None, use_jev=False)
    )
    assert response.llm_trace["path"] == "promises"
    assert "Lanzar cinco satélites" in response.answer
    assert "— cumplida." in response.answer


def test_herramienta_promesas_rota_no_rompe_el_chat(db, monkeypatch):
    from app.services import brain_promises_tools

    def _boom(*args, **kwargs):
        raise RuntimeError("herramienta rota")

    monkeypatch.setattr(brain_promises_tools, "answer_promises_question", _boom)
    rollbacks = []
    monkeypatch.setattr(db, "rollback", lambda: rollbacks.append(1))
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, NICO_QUESTION, "portfolio", None, use_jev=False)
    )
    assert response is not None
    assert response.llm_trace.get("path") != "promises"
    assert rollbacks == [1]  # la sesión queda limpia tras el fallo
