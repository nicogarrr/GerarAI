"""Notas de analistas del Cerebro (P9): solo lo guardado, verificación declarada.

Un rumor no verificado se etiqueta como rumor; un fragmento se etiqueta como
fragmento; nada se presenta como confirmado si no lo está.
"""

import asyncio
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Company
from app.models.analyst_note import AnalystNote
from app.models.entities import Base
from app.services import brain_analyst_notes_tool as tool
from app.services.brain_analyst_notes_tool import answer_analyst_notes_question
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


_SEQ = [0]


def _note(db, tenant=1, **over):
    _SEQ[0] += 1
    row = AnalystNote(
        tenant_id=tenant,
        company_id=over.get("company_id"),
        ticker=over.get("ticker", "ASTS"),
        firm=over.get("firm", "ScotiaBank"),
        firm_key=over.get("firm_key", "scotiabank"),
        analyst=over.get("analyst", "Andrés Coello"),
        note_date=over.get("note_date", date(2026, 11, 20)),
        action=over.get("action", "upgrade"),
        rating_old=over.get("rating_old", "Sector Perform"),
        rating_new=over.get("rating_new", "Sector Outperform"),
        pt_old=over.get("pt_old", Decimal("45")),
        pt_new=over.get("pt_new", Decimal("60")),
        currency=over.get("currency", "USD"),
        source_type=over.get("source_type", "news"),
        verification=over.get("verification", "verificado"),
        source_url=over.get("source_url", "https://example.com/nota"),
        dedupe_key=over.get("dedupe_key", f"dk-{_SEQ[0]}"),
    )
    db.add(row)
    db.commit()
    return row


# --- routing ---------------------------------------------------------------


def test_consenso_es_del_tool_de_consenso_no_de_notas(db):
    # El consenso (recuentos buy/hold/sell guardados) lo responde el tool de
    # consenso; el de notas no debe contestarlo, ni siquiera con su hueco.
    assert answer_analyst_notes_question(db, "¿cuál es el consenso de analistas de ASTS?") is None
    assert answer_analyst_notes_question(db, "recomendaciones de los analistas de ASTS") is None
    assert answer_analyst_notes_question(db, "analyst consensus for ASTS") is None
    assert answer_analyst_notes_question(db, "analyst recommendations on ASTS") is None


def test_routing_positivos():
    for q in (
        "¿qué dicen los analistas de ASTS?",
        "notas de analista de ASTS",
        "¿cuál es el precio objetivo de ASTS según analistas?",
        "analyst notes for ASTS",
        "price target of ASTS",
        "¿precio objetivo de ASTS?",
        "price target for ASTS?",
    ):
        assert tool._ASKS_NOTES_RE.search(q), q


def test_routing_negativos():
    assert not tool._ASKS_NOTES_RE.search("¿cómo son las velas de ASTS?")
    assert not tool._ASKS_NOTES_RE.search("¿qué catalizadores tiene ASTS?")


def test_concepto_no_enruta(db):
    assert answer_analyst_notes_question(db, "¿qué es el precio objetivo de ASTS?") is None
    assert answer_analyst_notes_question(db, "what is a price target for ASTS?") is None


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
    assert answer_analyst_notes_question(db, "¿qué dicen los analistas de ASTS y MSFT?") is None


# --- respuesta -------------------------------------------------------------


def test_con_datos(db):
    _note(db)
    resp = answer_analyst_notes_question(db, "¿qué dicen los analistas de ASTS?")
    assert "Notas de analistas registradas" in resp.answer
    assert (
        "20/11/2026: ScotiaBank (Andrés Coello) sube: rating Sector Perform -> Sector Outperform"
        in resp.answer
    )
    assert "precio objetivo 45 USD -> 60 USD" in resp.answer
    assert resp.confidence == 0.85
    assert not resp.insufficient_data
    assert resp.sources and resp.sources[0]["url"] == "https://example.com/nota"


def test_importe_con_miles_en_espanol(db):
    _note(db, pt_old=Decimal("45"), pt_new=Decimal("1250.75"))
    resp = answer_analyst_notes_question(db, "¿qué dicen los analistas de ASTS?")
    assert "precio objetivo 45 USD -> 1.250,75 USD" in resp.answer


def test_orden_fecha_descendente(db):
    _note(db, firm="Antigua", note_date=date(2026, 1, 10))
    _note(db, firm="Reciente", note_date=date(2026, 11, 20))
    resp = answer_analyst_notes_question(db, "¿qué dicen los analistas de ASTS?")
    cuerpo = [line for line in resp.answer.splitlines() if line.startswith("- ")]
    assert "Reciente" in cuerpo[0]
    assert "Antigua" in cuerpo[1]


def test_campos_ausentes_nd(db):
    _note(db, analyst=None, rating_old=None, pt_old=None, pt_new=None)
    resp = answer_analyst_notes_question(db, "¿qué dicen los analistas de ASTS?")
    assert "(N/D)" in resp.answer
    assert "rating N/D ->" in resp.answer
    assert "precio objetivo N/D -> N/D" in resp.answer


def test_rumor_etiquetado(db):
    _note(db, verification="rumor_no_verificado")
    resp = answer_analyst_notes_question(db, "¿qué dicen los analistas de ASTS?")
    assert "[rumor no verificado]" in resp.answer


def test_rumor_no_es_accion_de_la_firma(db):
    _note(db, verification="rumor_no_verificado", action="upgrade")
    resp = answer_analyst_notes_question(db, "¿qué dicen los analistas de ASTS?")
    linea = [line for line in resp.answer.splitlines() if line.startswith("- ")][0]
    assert "afirmación atribuida a ScotiaBank" in linea
    assert "sin confirmar" in linea
    assert "subida de rating" in linea
    # El verbo de acción de firma no puede aparecer como hecho:
    assert ") sube: rating" not in linea


def test_pt_sin_divisa_etiquetado(db):
    _note(db, currency=None)
    resp = answer_analyst_notes_question(db, "¿qué dicen los analistas de ASTS?")
    assert "precio objetivo 45 (divisa N/D) -> 60 (divisa N/D)" in resp.answer
    assert " 45 ->" not in resp.answer


def test_fragmento_etiquetado(db):
    _note(db, verification="fragmento")
    resp = answer_analyst_notes_question(db, "¿qué dicen los analistas de ASTS?")
    assert "[fragmento, sin cita completa verificada]" in resp.answer


def test_verificado_sin_etiqueta(db):
    _note(db, verification="verificado")
    resp = answer_analyst_notes_question(db, "¿qué dicen los analistas de ASTS?")
    assert "[rumor" not in resp.answer
    assert "[fragmento" not in resp.answer


def test_sin_datos_hueco_declarado(db):
    resp = answer_analyst_notes_question(db, "¿qué dicen los analistas de ASTS?")
    assert "No tengo ninguna nota de analista guardada de ASTS" in resp.answer
    assert resp.confidence == 0.2
    assert resp.insufficient_data


def test_solo_mi_tenant(db):
    db.info["tenant_id"] = 2
    _note(db, tenant=2, firm="Firma Ajena")
    db.info["tenant_id"] = 1
    resp = answer_analyst_notes_question(db, "¿qué dicen los analistas de ASTS?")
    assert "Firma Ajena" not in resp.answer


def test_solo_el_emisor_pedido(db):
    db.add(
        Company(
            ticker="KO",
            name="Coca-Cola",
            exchange="NYSE",
            currency="USD",
            company_type="operating",
            valuation_model="unassigned",
        )
    )
    db.commit()
    _note(db, firm="Firma ASTS")
    _note(db, firm="Firma KO", ticker="KO")
    resp = answer_analyst_notes_question(db, "¿qué dicen los analistas de ASTS?")
    assert "Firma ASTS" in resp.answer
    assert "Firma KO" not in resp.answer


def test_respuesta_en_ingles(db, monkeypatch):
    monkeypatch.setattr(tool, "_english", lambda: True)
    _note(db)
    resp = answer_analyst_notes_question(db, "what do analysts say about ASTS?")
    assert "Recorded analyst notes" in resp.answer
    assert "upgrades: rating Sector Perform -> Sector Outperform" in resp.answer
    assert "price target 45 USD -> 60 USD" in resp.answer


def test_importe_con_miles_en_ingles(db, monkeypatch):
    monkeypatch.setattr(tool, "_english", lambda: True)
    _note(db, pt_new=Decimal("1250.75"))
    resp = answer_analyst_notes_question(db, "what do analysts say about ASTS?")
    assert "price target 45 USD -> 1,250.75 USD" in resp.answer


def test_maximo_5_filas(db):
    for i in range(7):
        _note(db, firm=f"Firma {i}", note_date=date(2026, 1, i + 1))
    resp = answer_analyst_notes_question(db, "¿qué dicen los analistas de ASTS?")
    assert sum(1 for line in resp.answer.splitlines() if line.startswith("- ")) == 5


# --- wiring ----------------------------------------------------------------


def test_chat_responde_analistas_sin_llm(db):
    _note(db)
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(
            db, "¿qué dicen los analistas de ASTS?", "portfolio", None, use_jev=False
        )
    )
    assert "Notas de analistas registradas" in response.answer
    assert response.llm_trace["path"] == "analyst_notes"
    assert response.llm_trace["provider_calls"] == 0


def test_wiring_excepcion_hace_rollback_con_sesion_sucia(db, monkeypatch):
    def roto(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(tool, "answer_analyst_notes_question", roto)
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
            db, "¿qué dicen los analistas de ASTS?", "portfolio", None, use_jev=False
        )
    )
    assert response is not None
    assert rollbacks, "el wiring no hizo rollback"
    assert db.query(Company).filter_by(ticker="DIRTY").count() == 0
