"""Library and analysis validate amounts against the same literal quotation."""
from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models import KnowledgeChunk, KnowledgeDocument
from app.models.entities import Base
from app.services import knowledge_chat
from app.services.rag import RAGIndex
from tests.test_knowledge_analysis import good as analysis_payload
from tests.test_knowledge_chat import Provider

MARGIN = "El margen operativo se redujo un 12% en el ejercicio fiscal 2025."
INCOME = "El beneficio neto fue de −12 millones de USD en el ejercicio fiscal 2025."
REVENUE = "Los ingresos fueron 130 millones de USD al cierre del ejercicio fiscal 2025."
PERIODS = "El margen cayó un 12% en 2025. En 2024, el margen subió un 12%."
TWO_METRICS = "En 2025, el margen bruto se redujo un 12% y los ingresos aumentaron un 12%."
RATIO = "El margen operativo se redujo 120 puntos básicos durante el ejercicio fiscal 2025."
DATE = "La dirección presentó la cifra de ingresos de 130 millones de USD el 2025-10-19."
QUARTER = "Los ingresos fueron 130 millones USD en el Q1 2025, antes de la ampliación prevista."
BARE_DOLLAR = "Los ingresos fueron $130 millones al cierre del ejercicio fiscal 2025."
DOLLAR = "Net income was US$50 million in FY2025 according to the financial statements."
UNLABELED = "En total, se publicaron 11 informes independientes durante el ejercicio fiscal 2025."
RANGE = "El margen bruto se redujo del 12% al 9% durante 2025, tras el ajuste."
NEGATED = "El margen neto no subió un 12% durante el ejercicio fiscal 2025; no hubo cambio."


@pytest.fixture
def library(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    settings = knowledge_chat.get_settings().model_copy(update={
        "knowledge_rag_enabled": False, "opencode_go_model": "space-bunny-free",
    })
    monkeypatch.setattr(knowledge_chat, "get_settings", lambda: settings)
    monkeypatch.setattr("app.core.i18n.language_enabled", lambda: True)
    monkeypatch.setattr(RAGIndex, "search", lambda *_a, **_kw: [])
    with Session(engine, info={"tenant_id": 1}) as db:
        doc = KnowledgeDocument(tenant_id=1, title="Carta sintética", author="Autora de prueba",
                                document_type="fund_letter", status="ready")
        db.add(doc)
        db.flush()
        chunk = KnowledgeChunk(tenant_id=1, knowledge_document_id=doc.id, chunk_index=0,
                               content="Documento inicial", page_number=8)
        db.add(chunk)
        db.commit()
        yield db, doc, chunk
    engine.dispose()


def _seed(db, chunk, quote):
    chunk.content = f"Análisis de inversiones. {quote}"
    db.commit()


def _raw(chunk, quote, *texts):
    return {"answers": [{"text": text, "quote": quote, "chunk_id": chunk.id} for text in texts]}


def _ask(library, quote, *texts, lang="es"):
    from app.core.i18n import reset_language_scope, set_language_scope

    db, doc, chunk = library
    _seed(db, chunk, quote)
    token = set_language_scope(lang)
    try:
        return asyncio.run(knowledge_chat.ask_library(
            db, "inversiones", document_id=doc.id, provider=Provider(_raw(chunk, quote, *texts)),
        ))
    finally:
        reset_language_scope(token)


@pytest.mark.parametrize(("quote", "text"), [
    (MARGIN, "El margen operativo bajó un 12 % en el ejercicio fiscal 2025."),
    (INCOME, "El beneficio neto fue de -12 millones de USD en el ejercicio fiscal 2025."),
    (REVENUE, "En el ejercicio fiscal 2025, los ingresos fueron 130 millones de dólares."),
    (BARE_DOLLAR, "En el ejercicio fiscal 2025 los ingresos llegaron a $130 millones."),
    (REVENUE, "Los ingresos en el ejercicio fiscal 2025 fueron de 0,13 mil millones de USD."),
    (PERIODS, "El margen creció un 12% en 2024."),
    (TWO_METRICS, "El margen bruto cayó un 12% en 2025."),
    (TWO_METRICS, "Los ingresos subieron un 12% en 2025."),
    (RANGE, "El margen bruto bajó hasta el 9% en 2025."),
    (RATIO, "El margen operativo bajó 1,2 puntos porcentuales en el ejercicio fiscal 2025."),
    (DATE, "El 2025-10-19, los ingresos comunicados fueron de 130 millones de USD."),
    (QUARTER, "En el primer trimestre de 2025, los ingresos fueron 130 millones de USD."),
    (UNLABELED, "El ejercicio fiscal 2025 contó con 11 publicaciones independientes."),
])
def test_literal_amounts_and_valid_paraphrases_stay_visible(library, quote, text):
    result = _ask(library, quote, text)
    assert result["status"] == "ok"
    assert result["answers"][0]["text"] == text
    assert result["answers"][0]["citation"]["quote"] == quote


def test_english_dollars_with_verified_scale_and_period(library):
    text = "Net income reached USD 0.05 billion in FY2025."
    result = _ask(library, DOLLAR, text, lang="en")
    assert result["status"] == "ok"
    assert result["answers"][0]["text"] == text


@pytest.mark.parametrize(("quote", "text"), [
    (MARGIN, "El margen operativo creció un 12 % en el ejercicio fiscal 2025."),
    (MARGIN, "En el ejercicio fiscal 2025, el margen operativo se situó en el 12 %."),
    (INCOME, "El beneficio neto fue de +12 millones de USD en el ejercicio fiscal 2025."),
    (INCOME, "El beneficio neto fue de 12 millones de USD en el ejercicio fiscal 2025."),
    (REVENUE, "Los ingresos fueron 130 millones de EUR en el ejercicio fiscal 2025."),
    (BARE_DOLLAR, "Los ingresos fueron de 130 millones de USD en el ejercicio fiscal 2025."),
    (REVENUE, "Los ingresos fueron 130 mil USD en el ejercicio fiscal 2025."),
    (PERIODS, "El margen creció un 12% en 2025."),
    (TWO_METRICS, "El margen bruto subió un 12% en 2025."),
    (TWO_METRICS, "Los ingresos se redujeron un 12% en 2025."),
    (RATIO, "El margen operativo bajó un 120% en el ejercicio fiscal 2025."),
    (RATIO, "El margen operativo bajó un 1,2% en el ejercicio fiscal 2025."),
    (DATE, "El 2025-10-20, los ingresos comunicados fueron de 130 millones de USD."),
    (QUARTER, "En el ejercicio fiscal de 2025, los ingresos fueron 130 millones de USD."),
    (NEGATED, "El margen neto subió un 12% durante el ejercicio fiscal 2025."),
    (REVENUE, "El marcador S&P500 respalda los ingresos por 130 millones de USD en 2025."),
    (MARGIN, "El margen operativo se redujo 12x en el ejercicio fiscal 2025."),
    (RANGE, "El margen bruto bajó un 12% en 2025."),
    (RANGE, "El margen bruto bajó hasta el 12% en 2025."),
])
def test_incompatible_figures_fall_back_to_literal_fragments(library, quote, text):
    result = _ask(library, quote, text)
    assert result["status"] == "fragmentos" and "no superaron" in result["message"]
    assert all(answer["text"] is None for answer in result["answers"])


def test_api_keeps_the_good_answer_without_showing_an_overstated_peer(library, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.routes import knowledge as route

    db, doc, chunk = library
    _seed(db, chunk, TWO_METRICS)
    good = "En 2025, el margen bruto bajó un 12%."
    bad = "En 2025, el margen bruto subió un 12%."
    provider = Provider(_raw(chunk, TWO_METRICS, good, bad))
    monkeypatch.setattr(knowledge_chat, "create_chat_llm_provider", lambda *_a: provider)

    api = FastAPI()
    api.include_router(route.router, prefix="/api/knowledge")
    api.dependency_overrides[route.get_db] = lambda: db

    with TestClient(api) as client:
        response = client.post("/api/knowledge/chat", json={"question": "inversiones", "document_id": doc.id})
    assert response.status_code == 200 and response.json()["status"] == "ok"
    assert [a["text"] for a in response.json()["answers"]] == [good]
    assert response.json()["answers"][0]["citation"]["quote"] == TWO_METRICS


def test_analysis_citations_use_the_same_rule_and_keep_scenario_probabilities(library):
    db, doc, chunk = library
    _seed(db, chunk, TWO_METRICS)
    payload = analysis_payload(chunk.id)
    for part in [*payload["tesis"], payload["error"], *payload["modelos"]]:
        part["quote"] = TWO_METRICS
    for correct in (True, False):
        payload["tesis"][0]["text"] = (
            "El margen bruto bajó un 12% en 2025." if correct
            else "El margen bruto subió un 12% en 2025."
        )
        result = asyncio.run(knowledge_chat.ask_library(
            db, "inversiones", document_id=doc.id, mode="analisis", provider=Provider(payload),
        ))
        if correct:
            assert result["status"] == "ok"
            assert [s["probabilidad"] for s in result["analysis"]["escenarios"]] == [50, 30, 20]
        else:
            assert result["status"] == "fragmentos" and "analysis" not in result
