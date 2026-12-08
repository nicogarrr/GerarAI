"""Catalizadores del Cerebro (P8): solo lo guardado, hueco declarado.

Cada catalizador abierto sale con título, tipo, fecha (N/D si no tiene) y
materialidad sobre 10; nada se inventa.
"""

import asyncio
from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Company
from app.models.entities import Base, Catalyst
from app.services import brain_catalysts_tool as tool
from app.services.brain_catalysts_tool import answer_catalysts_question
from app.services.chat_service import ChatService


class _LLMCaido:
    name = "caido"

    async def complete(self, request):
        raise RuntimeError("proveedor caido")


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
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


def _company_id(db) -> int:
    return db.query(Company).filter_by(ticker="ASTS").one().id


def _cat(db, tenant=1, **over):
    row = Catalyst(
        tenant_id=tenant,
        company_id=over.get("company_id", _company_id(db)),
        title=over.get("title", "Resultados T4 2026"),
        due_date=over.get("due_date", date(2027, 2, 15)),
        catalyst_type=over.get("catalyst_type", "earnings"),
        materiality_score=over.get("materiality_score", 8),
        status=over.get("status", "open"),
    )
    db.add(row)
    db.commit()
    return row


# --- routing ---------------------------------------------------------------


def test_routing_positivos():
    for q in (
        "¿qué catalizadores tiene ASTS?",
        "catalizador de ASTS",
        "catalysts for ASTS",
    ):
        assert tool._ASKS_CATALYSTS_RE.search(q), q


def test_routing_negativos():
    assert not tool._ASKS_CATALYSTS_RE.search("¿cómo son las velas de ASTS?")
    assert not tool._ASKS_CATALYSTS_RE.search("¿qué noticias hay de ASTS?")


def test_concepto_no_enruta(db):
    assert answer_catalysts_question(db, "¿qué es un catalizador en ASTS?") is None
    assert answer_catalysts_question(db, "what is a catalyst for ASTS?") is None


def test_dos_companias_no_enruta(db):
    db.add(
        Company(
            ticker="MSFT",
            name="Microsoft",
            exchange="NASDAQ",
            currency="USD",
            company_type="operating",
            valuation_model="unassigned",
        )
    )
    db.commit()
    assert answer_catalysts_question(db, "¿qué catalizadores tienen ASTS y MSFT?") is None


# --- respuesta -------------------------------------------------------------


def test_con_datos(db):
    _cat(db)
    resp = answer_catalysts_question(db, "¿qué catalizadores tiene ASTS?")
    assert "Catalizadores abiertos guardados" in resp.answer
    assert "Resultados T4 2026 (earnings), fecha 15/02/2027, materialidad 8/10." in resp.answer
    assert resp.confidence == 0.85
    assert not resp.insufficient_data


def test_orden_fecha_ascendente_y_sin_fecha_al_final(db):
    _cat(db, title="Lejano", due_date=date(2027, 6, 1))
    _cat(db, title="Sin fecha", due_date=None)
    _cat(db, title="Cercano", due_date=date(2026, 12, 20))
    resp = answer_catalysts_question(db, "¿qué catalizadores tiene ASTS?")
    cuerpo = [line for line in resp.answer.splitlines() if line.startswith("- ")]
    assert cuerpo[0].startswith("- Cercano")
    assert cuerpo[1].startswith("- Lejano")
    assert cuerpo[2].startswith("- Sin fecha")
    assert "fecha N/D" in cuerpo[2]


def test_solo_abiertos(db):
    _cat(db, title="Cerrado", status="done")
    resp = answer_catalysts_question(db, "¿qué catalizadores tiene ASTS?")
    assert "Cerrado" not in resp.answer
    assert "No tengo ningún catalizador abierto" in resp.answer


def test_sin_datos_hueco_declarado(db):
    resp = answer_catalysts_question(db, "¿qué catalizadores tiene ASTS?")
    assert "No tengo ningún catalizador abierto guardado de ASTS" in resp.answer
    assert resp.confidence == 0.2
    assert resp.insufficient_data


def test_solo_el_emisor_pedido(db):
    db.add(
        Company(
            ticker="MSFT",
            name="Microsoft",
            exchange="NASDAQ",
            currency="USD",
            company_type="operating",
            valuation_model="unassigned",
        )
    )
    db.commit()
    _cat(db, title="Catalizador ASTS")
    _cat(db, title="Catalizador MSFT", company_id=db.query(Company).filter_by(ticker="MSFT").one().id)
    resp = answer_catalysts_question(db, "¿qué catalizadores tiene ASTS?")
    assert "Catalizador ASTS" in resp.answer
    assert "Catalizador MSFT" not in resp.answer


def test_solo_mi_tenant(db):
    db.info["tenant_id"] = 2
    _cat(db, tenant=2, title="Catalizador Ajeno")
    db.info["tenant_id"] = 1
    resp = answer_catalysts_question(db, "¿qué catalizadores tiene ASTS?")
    assert "Catalizador Ajeno" not in resp.answer


def test_materialidad_por_defecto_5(db):
    _cat(db, materiality_score=None)
    resp = answer_catalysts_question(db, "¿qué catalizadores tiene ASTS?")
    assert "materialidad 5/10" in resp.answer


def test_respuesta_en_ingles(db, monkeypatch):
    monkeypatch.setattr(tool, "_english", lambda: True)
    _cat(db)
    resp = answer_catalysts_question(db, "what catalysts does ASTS have?")
    assert "Open saved catalysts" in resp.answer
    assert "due 2027-02-15, materiality 8/10." in resp.answer


def test_maximo_5_filas(db):
    for i in range(7):
        _cat(db, title=f"Cat {i}", due_date=date(2027, 1, i + 1))
    resp = answer_catalysts_question(db, "¿qué catalizadores tiene ASTS?")
    assert sum(1 for line in resp.answer.splitlines() if line.startswith("- ")) == 5


# --- wiring ----------------------------------------------------------------


def test_chat_responde_catalizadores_sin_llm(db):
    _cat(db)
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(
            db, "¿qué catalizadores tiene ASTS?", "portfolio", None, use_jev=False
        )
    )
    assert "Catalizadores abiertos guardados" in response.answer
    assert response.llm_trace["path"] == "catalysts"
    assert response.llm_trace["provider_calls"] == 0


def test_wiring_excepcion_hace_rollback_con_sesion_sucia(db, monkeypatch):
    def roto(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(tool, "answer_catalysts_question", roto)
    rollbacks = []
    original_rollback = db.rollback
    monkeypatch.setattr(db, "rollback", lambda: (rollbacks.append(1), original_rollback()))
    db.add(
        Company(
            ticker="DIRTY",
            name="Dirty Co",
            exchange="NASDAQ",
            currency="USD",
            company_type="operating",
            valuation_model="unassigned",
        )
    )
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(
            db, "¿qué catalizadores tiene ASTS?", "portfolio", None, use_jev=False
        )
    )
    assert response is not None
    assert rollbacks, "el wiring no hizo rollback"
    assert db.query(Company).filter_by(ticker="DIRTY").count() == 0
