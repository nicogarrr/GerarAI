"""Regresión capturas Nicolás 2026-12-21 (Cerebro en móvil).

1. «¿Qué noticias hay de mis empresas?» volcaba titulares en inglés y ruido
   local (conductor fallecido, reunión en Brookfield pueblo).
2. «¿Qué riesgos ves en lo que acabas de decir?» perdía el hilo y volcaba
   fragmentos de biblioteca (Numantia/Howard Marks) en inglés.
"""
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, NewsEvent, Position
from app.schemas import ChatResponse, ChatTurn
from app.services.brain_data_tools import answer_data_question, spanish_news_headline
from app.services.chat_synthesis_service import (
    ChatSynthesisService,
    _history_for_prompt,
    is_followup_reference,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session


def _company(db, ticker, name):
    comp = Company(ticker=ticker, name=name, exchange="NASDAQ", currency="USD",
                   company_type="holding", valuation_model="unassigned")
    db.add(comp)
    db.flush()
    db.add(Position(tenant_id=1, company_id=comp.id, quantity=Decimal("10"),
                    average_cost=Decimal("10"), market_value=Decimal("100")))
    return comp


def _news(db, comp, title, score, event_type="general_news"):
    db.add(NewsEvent(tenant_id=1, company_id=comp.id,
                     date=datetime(2026, 12, 20, tzinfo=UTC), title=title,
                     source="Yahoo", summary="", event_type=event_type,
                     materiality_score=score, url="https://example.com/n"))


def test_noticias_cartera_solo_materiales_y_en_espanol(db):
    uber = _company(db, "UBER", "Uber Technologies")
    bn = _company(db, "BN", "Brookfield Corporation")
    _news(db, uber, "Bayport Uber driver dies in LIE crash; family GoFundMe tops $25K", 3)
    _news(db, uber, "Sex offender gets 27 years after sending Uber to pick her up", 3)
    _news(db, bn, "New Year's Eve OPEN Alcoholics Anonymous Meeting - Riverside-Brookfield", 3)
    _news(db, uber, "Uber signs new partnership deal with DoorDash", 5, "contract")
    db.commit()
    resp = answer_data_question(db, "¿Qué noticias hay de mis empresas?")
    assert resp is not None
    assert "driver dies" not in resp.answer
    assert "Sex offender" not in resp.answer
    assert "Alcoholics Anonymous" not in resp.answer
    assert "signs new partnership" not in resp.answer  # nunca inglés crudo
    assert "Contrato o acuerdo" in resp.answer
    assert "idioma original" not in resp.answer
    assert len(resp.sources) == 1


def test_sin_noticias_materiales_no_vuelca_ruido(db):
    uber = _company(db, "UBER", "Uber Technologies")
    _news(db, uber, "Bayport Uber driver dies in crash", 3)
    db.commit()
    resp = answer_data_question(db, "¿Qué noticias hay de mis empresas?")
    assert "No hay noticias materiales" in resp.answer
    assert resp.sources == []


def test_titular_espanol_se_conserva():
    event = SimpleNamespace(title="Uber firma un acuerdo nuevo", event_type="contract",
                            metadata_={})
    assert spanish_news_headline(event) == "Uber firma un acuerdo nuevo"


def test_titular_ingles_sin_marcas_no_se_cuela_en_crudo():
    # Sin marcas inglesas claras, pero tampoco españolas: descriptor, no crudo.
    event = SimpleNamespace(
        title="Apple stock is at a record high but is it warranted given slowing demand?",
        event_type="earnings", metadata_={})
    assert spanish_news_headline(event) == (
        "Resultados o previsiones (titular original en la fuente enlazada)")


def test_hilo_conserva_antecedente_sin_cifras_privadas():
    history = [
        ChatTurn(role="user", content="¿Qué noticias hay de mis empresas?"),
        ChatTurn(role="assistant", content=(
            "Noticias materiales de tus posiciones abiertas: UBER contrato, "
            "peso 12,5 % y valor 1.234,56 €.")),
    ]
    kept = _history_for_prompt(history, keep_private_topic=True)
    assert len(kept) == 2
    assert "UBER" in kept[1]["content"]
    assert "12" not in kept[1]["content"] and "1.234" not in kept[1]["content"]
    # Sin referencia al hilo, el turno privado sigue sin viajar.
    assert len(_history_for_prompt(history)) == 1


def test_referencia_al_hilo_se_detecta():
    assert is_followup_reference("¿Qué riesgos ves en lo que acabas de decir?")
    assert not is_followup_reference("¿Qué riesgos tiene ASTS?")


def test_fallback_seguimiento_no_vuelca_fragmentos():
    baseline = ChatResponse(
        answer="", model="deterministic", prompt_version="t", confidence=0,
        sources=[{"type": "knowledge_chunk", "id": 7, "title": "Carta 2024",
                  "author": "Numantia", "text": "Compramos en 2024."}],
    )
    out = ChatSynthesisService._general_fallback(
        baseline, reason="provider_or_guard_failure",
        question="¿Qué riesgos ves en lo que acabas de decir?",
    )
    assert "fragmentos de la biblioteca" not in out.answer
    assert "Numantia" not in out.answer
    assert out.sources == []
