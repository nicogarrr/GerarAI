"""Estimaciones y precio objetivo de analistas: sin fuente oficial guardada, la respuesta lo dice y no da cifras."""
import asyncio

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Company
from app.models.entities import Base
from app.services.chat_service import ChatService

NO_FIGURES = ("No tengo estimaciones de BPA/ingresos ni precio objetivo de analistas de fuente oficial guardadas "
              "de esta empresa, así que no te doy cifras. No he consultado ningún proveedor en directo.")


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        row = Company(ticker="ASTS", name="AST SpaceMobile", currency="USD", exchange="NASDAQ",
                      company_type="operating", valuation_model="unassigned")
        session.add(row)
        session.flush()
        yield session


def ask(db, q):
    return asyncio.run(ChatService().answer(db, q, "portfolio", None))


@pytest.mark.parametrize("question", [
    "precio objetivo de los analistas para ASTS",
    "¿cuáles son las estimaciones de los analistas de ASTS?",
    "consenso de precio objetivo de ASTS por analistas",
    "estimaciones de BPA de ASTS según los analistas",
    "analyst price target for ASTS",
    "what are analysts' revenue estimates for ASTS",
    "consensus EPS for ASTS",
    "los analistas esperan un BPA de ASTS",
    "ASTS price target according to analysts",
])
def test_honest_no_figures_answer(db, question):
    r = ask(db, question)
    assert r.llm_trace["path"] == "company_estimates_unavailable"
    assert NO_FIGURES in r.answer
    assert r.sources == []
    assert "$" not in r.answer and "ingiere" not in r.answer


def test_english_answer(db, monkeypatch):
    from app.services import brain_data_tools

    monkeypatch.setattr(brain_data_tools, "_english", lambda: True)
    r = ask(db, "analyst price target for ASTS")
    assert "official or licensed source" in r.answer and "won't give figures. I haven't checked a provider live." in r.answer


def test_unrelated_question_not_captured(db):
    r = ask(db, "¿Precio de ASTS?")
    assert (r.llm_trace or {}).get("path") != "company_estimates_unavailable"


def test_without_named_company_not_captured(db):
    r = ask(db, "estimaciones de los analistas de una empresa cualquiera")
    assert (r.llm_trace or {}).get("path") != "company_estimates_unavailable"


def test_consensus_of_recommendations_keeps_its_own_route(db):
    r = ask(db, "¿cuál es el consenso de analistas de ASTS?")
    assert (r.llm_trace or {}).get("path") != "company_estimates_unavailable"
