"""Cada cifra del ranking de posiciones lleva la fecha del dato guardado y su fuente.

Antes: «Tu posición con el valor más alto es X: 4.000 €... Le sigue Y con 2.500 €.» salía sin
fecha y con UNA sola fuente (la de X): la cifra de Y no tenía fuente.
"""
import asyncio
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, Position
from app.services.chat_service import ChatService


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session


def _add(db, ticker, value, as_of, cost=5):
    comp = Company(ticker=ticker, name=ticker, exchange="NYSE", company_type="holding", valuation_model="unassigned")
    db.add(comp)
    db.flush()
    db.add(Position(tenant_id=1, company_id=comp.id, quantity=Decimal("10"), average_cost=Decimal(str(cost)),
                    market_value=Decimal(str(value)), currency="EUR", base_currency="EUR", as_of=as_of))


def _ask(db, q):
    return asyncio.run(ChatService().answer(db, q, "portfolio", None))


def test_es_ranking_has_date_and_source_for_each_figure(db):
    _add(db, "AAA", 300, date(2026, 10, 27))
    _add(db, "BBB", 100, date(2026, 10, 27))
    db.commit()
    r = _ask(db, "¿Cuál es mi mayor posición?")
    assert r.llm_trace["path"] == "portfolio_ranking"
    assert "Datos a 27 oct 2026." in r.answer
    assert {s["title"] for s in r.sources} == {"Posición AAA", "Posición BBB"}


def test_date_is_the_oldest_of_the_cited_positions(db):
    _add(db, "AAA", 300, date(2026, 10, 27))
    _add(db, "BBB", 100, date(2026, 9, 1))
    db.commit()
    r = _ask(db, "¿Cuál es mi mayor posición?")
    assert "Datos a 1 sep 2026." in r.answer
    assert "27 oct" not in r.answer


def test_single_position_has_date_and_one_source(db):
    _add(db, "AAA", 300, date(2026, 10, 27))
    db.commit()
    r = _ask(db, "¿Cuál es mi mayor posición?")
    assert "Datos a 27 oct 2026." in r.answer
    assert len(r.sources) == 1


def test_cost_ranking_has_date_too(db):
    _add(db, "AAA", 300, date(2026, 10, 27))
    _add(db, "BBB", 100, date(2026, 10, 27))
    db.commit()
    r = _ask(db, "¿Qué posición tiene el coste medio más alto?")
    assert r.llm_trace["path"] == "portfolio_ranking"
    assert "Datos a 27 oct 2026." in r.answer


def test_en_ranking_has_date_and_both_sources(db, monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setenv("I18N_GENERATION_ENABLED", "true")
    get_settings.cache_clear()
    from app.services import chat_service
    monkeypatch.setattr(chat_service, "_english", lambda: True)
    _add(db, "AAA", 300, date(2026, 10, 27))
    _add(db, "BBB", 100, date(2026, 10, 27))
    db.commit()
    r = _ask(db, "What's my biggest position?")
    assert r.answer.startswith("Your largest position by value is AAA")
    assert "Data as of Oct 27, 2026." in r.answer
    assert {s["title"] for s in r.sources} == {"Position AAA", "Position BBB"}


def test_value_weight_uses_oldest_of_all_positions_cost_only_the_cited(db):
    _add(db, "AAA", 300, date(2026, 10, 27), cost=30)
    _add(db, "BBB", 200, date(2026, 10, 27), cost=20)
    _add(db, "CCC", 100, date(2026, 8, 1), cost=1)
    db.commit()
    # El peso depende del total de la cartera: cuenta el dato más viejo de todas.
    assert "Datos a 1 ago 2026." in _ask(db, "¿Cuál es mi mayor posición?").answer
    # El coste medio solo usa las dos citadas (AAA y BBB).
    r = _ask(db, "¿Qué posición tiene el coste medio más alto?")
    assert {s["title"] for s in r.sources} == {"Posición AAA", "Posición BBB"}
    assert "Datos a 27 oct 2026." in r.answer
