"""«Todavía no tengo hechos financieros» solo cuando se preguntó por cifras.

Medido con 30 preguntas reales sobre la semilla de Nico: 8/30 respuestas llevaban el párrafo de
hechos financieros ausentes, y en 4-5 la pregunta era de tesis, catalizadores, riesgos, noticias
o margen de seguridad. Además el texto pedía «ingerir» fuentes, cosa que el usuario no puede hacer.
"""
import asyncio

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.i18n import _request_language, set_language_scope
from app.models.entities import Base, Company, ThesisVersion
from app.services.chat_service import ChatService

GAP_ES = "Todavía no tengo hechos financieros fiables almacenados para ASTS."
GAP_EN = "I don't have reliable stored financial facts for ASTS."


@pytest.fixture(autouse=True)
def _flag(monkeypatch):
    monkeypatch.setenv("I18N_GENERATION_ENABLED", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _db(language="es", thesis=True):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    db.info["tenant_id"] = 1
    db.info["language"] = language
    co = Company(ticker="ASTS", name="AST SpaceMobile", exchange="NASDAQ", currency="USD",
                 company_type="platform", valuation_model="unassigned")
    db.add(co)
    db.flush()
    if thesis:
        db.add(ThesisVersion(company_id=co.id, version=2, status="published", rating="buy",
                             thesis_markdown="t", executive_summary="Resumen"))
    db.commit()
    return db


def ask(db, question):
    token = set_language_scope(db.info["language"])
    try:
        return asyncio.run(ChatService().answer(db, question, "portfolio", None, use_jev=False))
    finally:
        _request_language.reset(token)


@pytest.mark.parametrize("question", [
    "¿cuál es mi tesis de ASTS?",
    "¿qué catalizadores tiene ASTS?",
    "¿qué riesgos tiene mi tesis de ASTS?",
    "últimas noticias de ASTS",
    "¿cuál es el margen de seguridad de ASTS?",
    "¿cuándo se invalida la tesis de ASTS?",
])
def test_non_financial_question_has_no_missing_facts_paragraph(question):
    r = ask(_db(), question)
    assert "hechos financieros" not in r.answer, r.answer
    assert "Aun faltan datos" not in r.answer
    assert "ingiere" not in r.answer and "ingiérelos" not in r.answer
    assert r.answer.strip()


@pytest.mark.parametrize("question", [
    "¿cuál fue el BPA de ASTS el último año?",
    "¿cuántos ingresos tuvo ASTS?",
    "¿cuál es el margen operativo de ASTS?",
    "cuéntame de ASTS",
])
def test_financial_question_keeps_honest_no_data(question):
    r = ask(_db(), question)
    assert GAP_ES in r.answer, r.answer
    assert "ingiere" not in r.answer and "ingiérelos" not in r.answer and "SEC" not in r.answer


def test_thesis_question_still_shows_the_thesis():
    answer = ask(_db(), "¿cuál es mi tesis de ASTS?").answer
    assert "Tesis archivada v2" in answer


def test_news_question_without_news_is_not_empty():
    r = ask(_db(thesis=False), "últimas noticias de ASTS")
    assert "No tengo noticias guardadas de ASTS" in r.answer
    assert "hechos financieros" not in r.answer


def test_nothing_else_to_say_falls_back_to_honest_gap():
    r = ask(_db(thesis=False), "¿qué riesgos tiene ASTS?")
    assert r.answer.strip()


@pytest.mark.parametrize("question", ["What is the thesis for ASTS?", "latest news on ASTS", "what catalysts does ASTS have?"])
def test_english_non_financial_has_no_gap(question):
    r = ask(_db("en"), question)
    assert "financial facts" not in r.answer and "Still missing" not in r.answer, r.answer
    assert "ingest" not in r.answer


@pytest.mark.parametrize("question", ["What is the revenue of ASTS?", "Tell me about ASTS"])
def test_english_financial_keeps_honest_no_data(question):
    r = ask(_db("en"), question)
    assert GAP_EN in r.answer, r.answer
    assert "ingest" not in r.answer and "SEC" not in r.answer


def test_riesgos_and_invalida_tokens_suppress_the_gap_when_there_is_something_else_to_say():
    for q in ("riesgos de ASTS", "¿cuándo se invalida ASTS?"):
        assert "hechos financieros" not in ask(_db(thesis=True), q).answer, q


def test_nothing_else_to_say_answers_with_the_honest_gap_alone():
    assert ask(_db(thesis=False), "¿cuándo se invalida ASTS?").answer == GAP_ES


def test_english_nothing_else_to_say_answers_with_the_honest_gap_alone():
    assert ask(_db("en", thesis=False), "when is ASTS invalidated?").answer == GAP_EN


def test_figure_asked_inside_a_news_question_keeps_the_gap():
    r = ask(_db(thesis=False), "noticias sobre ingresos de ASTS")
    assert GAP_ES in r.answer
    r = ask(_db("en", thesis=False), "news about ASTS revenue")
    assert GAP_EN in r.answer
