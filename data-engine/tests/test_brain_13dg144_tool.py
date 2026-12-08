"""13D/G y Form 144 del Cerebro (P7): solo lo guardado, huecos declarados.

Un 13D/G se presenta tal como se declaró (enmiendas marcadas, campos N/D);
un Form 144 se declara SIEMPRE como venta propuesta, nunca ejecutada, y la
fecha aproximada se atribuye al filer.
"""

import asyncio

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Company, Schedule13DGFiling
from app.models.entities import Base, Form144Notice
from app.services import brain_13dg144_tool as tool
from app.services.brain_13dg144_tool import answer_13dg144_question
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


def _next():
    _SEQ[0] += 1
    return f"acc-{_SEQ[0]}"


def _dg(db, tenant=1, **over):
    row = Schedule13DGFiling(
        tenant_id=tenant,
        accession_number=over.get("accession_number", _next()),
        form=over.get("form", "SC 13D"),
        is_amendment=over.get("is_amendment", False),
        issuer_cik="1000",
        issuer_ticker=over.get("issuer_ticker", "ASTS"),
        holder_name=over.get("holder_name", "Fondo Uno"),
        aggregate_shares=over.get("aggregate_shares", 5_000_000.0),
        percent_of_class=over.get("percent_of_class", 7.25),
        filing_date=over.get("filing_date", "2026-11-30"),
        source_url=over.get("source_url", "https://www.sec.gov/Archives/edgar/data/x/0001-index.htm"),
        parser_version="v1",
        status="parsed",
    )
    db.add(row)
    db.commit()
    return row


def _144(db, tenant=1, **over):
    row = Form144Notice(
        tenant_id=tenant,
        accession_number=over.get("accession_number", _next()),
        form=over.get("form", "144"),
        is_amendment=over.get("is_amendment", False),
        issuer_cik="1000",
        issuer_ticker=over.get("issuer_ticker", "ASTS"),
        seller_name=over.get("seller_name", "Abel Avellan"),
        relationships=over.get("relationships", ["Officer", "Director"]),
        shares_to_sell=over.get("shares_to_sell", 100_000.0),
        aggregate_market_value=over.get("aggregate_market_value", 5_400_000.0),
        approx_sale_date=over.get("approx_sale_date", "2026-12-15"),
        filing_date=over.get("filing_date", "2026-12-01"),
        source_url=over.get("source_url", "https://www.sec.gov/Archives/edgar/data/x/0002-index.htm"),
        parser_version="v1",
        status="parsed",
    )
    db.add(row)
    db.commit()
    return row


def _ko(db):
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


# --- routing ---------------------------------------------------------------


def test_routing_13dg_positivos():
    for q in (
        "¿quién ha cruzado el 5% en ASTS?",
        "¿qué dice el 13D de ASTS?",
        "13G de ASTS",
        "¿tiene ASTS participaciones significativas nuevas?",
        "schedule 13D de ASTS",
    ):
        assert tool._ASKS_13DG_RE.search(q), q


def test_routing_144_positivos():
    for q in (
        "¿hay ventas planificadas de insiders de ASTS?",
        "¿qué Form 144 hay de ASTS?",
        "formulario 144 de ASTS",
        "¿algún aviso de venta de insider en ASTS?",
    ):
        assert tool._ASKS_144_RE.search(q), q


def test_routing_negativos():
    assert not tool._ASKS_13DG_RE.search("¿cuánto rinde un 5% anual?")
    assert not tool._ASKS_144_RE.search("¿cuánto es 144 entre 12?")
    assert not tool._ASKS_13DG_RE.search("¿cómo son las velas de ASTS?")


def test_concepto_no_enruta(db):
    assert answer_13dg144_question(db, "¿qué es un 13D en ASTS?") is None
    assert answer_13dg144_question(db, "¿qué es un Form 144?") is None
    assert answer_13dg144_question(db, "¿qué es el Form 144 de ASTS?") is None
    assert answer_13dg144_question(db, "¿qué significa un 13D de ASTS?") is None
    assert answer_13dg144_question(db, "what's a 13D for ASTS?") is None
    assert answer_13dg144_question(db, "what is a 13D ASTS?") is None


def test_13dg_sin_separador_no_enruta(db):
    assert answer_13dg144_question(db, "¿qué dice el 13DG de ASTS?") is None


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
    assert answer_13dg144_question(db, "¿quién ha cruzado el 5% en ASTS y MSFT?") is None


# --- 13D/G -----------------------------------------------------------------


def test_13dg_con_datos(db):
    _dg(db)
    _dg(
        db,
        accession_number="0003",
        is_amendment=True,
        holder_name="Fondo Dos",
        percent_of_class=None,
        aggregate_shares=None,
        filing_date="2026-12-05",
        form="SC 13D/A",
    )
    resp = answer_13dg144_question(db, "¿quién ha cruzado el 5% en ASTS?")
    assert resp is not None
    assert "Titulares por encima del 5 %" in resp.answer
    # Orden: el más reciente primero.
    assert resp.answer.index("Fondo Dos") < resp.answer.index("Fondo Uno")
    assert (
        "Fondo Dos: N/D de la clase, N/D acciones. SC 13D/A (enmienda), presentado el 2026-12-05."
        in resp.answer
    )
    assert "Fondo Uno: 7,25 % de la clase" in resp.answer
    assert resp.confidence == 0.85
    assert resp.sources and resp.sources[0]["type"] == "schedule_13dg"
    assert resp.llm_trace["path"] == "13dg144" and resp.llm_trace["provider_calls"] == 0


def test_13dg_sin_datos_hueco_declarado(db):
    resp = answer_13dg144_question(db, "¿quién ha cruzado el 5% en ASTS?")
    assert resp is not None
    assert "No tengo ningún 13D/G guardado de ASTS" in resp.answer
    assert "Fondo" not in resp.answer
    assert resp.confidence == 0.2
    assert resp.sources == []


def test_13dg_sin_fecha_sale_nd(db):
    _dg(db, holder_name="Fondo Sin Fecha", filing_date=None)
    resp = answer_13dg144_question(db, "¿quién ha cruzado el 5% en ASTS?")
    assert "Fondo Sin Fecha" in resp.answer
    assert "N/D" in resp.answer


def test_13dg_solo_el_emisor_pedido(db):
    _ko(db)
    _dg(db, holder_name="Fondo ASTS")
    _dg(db, holder_name="Fondo KO", issuer_ticker="KO")
    resp = answer_13dg144_question(db, "¿quién ha cruzado el 5% en ASTS?")
    assert "Fondo ASTS" in resp.answer
    assert "Fondo KO" not in resp.answer


def test_13dg_solo_mi_tenant(db):
    db.info["tenant_id"] = 2
    _dg(db, tenant=2, holder_name="Fondo Ajeno")
    db.info["tenant_id"] = 1
    resp = answer_13dg144_question(db, "¿quién ha cruzado el 5% en ASTS?")
    assert "No tengo ningún 13D/G guardado" in resp.answer
    assert "Fondo Ajeno" not in resp.answer


# --- Form 144 ----------------------------------------------------------------


def test_144_con_datos_siempre_propuesta(db):
    _144(db)
    resp = answer_13dg144_question(db, "¿hay ventas planificadas de insiders de ASTS?")
    assert resp is not None
    assert "ventas PROPUESTAS, no ejecutadas" in resp.answer
    assert "nunca suman a los totales de venta" in resp.answer
    assert "Abel Avellan (Officer, Director): aviso de venta de 100.000 acciones" in resp.answer
    assert "fecha declarada por el filer: 2026-12-15" in resp.answer
    assert resp.confidence == 0.85
    assert resp.sources[0]["type"] == "form144"


def test_144_campos_ausentes_nd(db):
    _144(db, shares_to_sell=None, aggregate_market_value=None, approx_sale_date=None, relationships=[])
    resp = answer_13dg144_question(db, "¿qué Form 144 hay de ASTS?")
    assert "aviso de venta de N/D acciones (N/D USD), fecha declarada por el filer: N/D" in resp.answer


def test_144_sin_datos_hueco_declarado(db):
    resp = answer_13dg144_question(db, "¿qué Form 144 hay de ASTS?")
    assert "No tengo ningún Form 144 guardado de ASTS" in resp.answer
    assert resp.confidence == 0.2


def test_144_solo_el_emisor_pedido(db):
    _ko(db)
    _144(db, seller_name="Vendedor ASTS")
    _144(db, seller_name="Vendedor KO", issuer_ticker="KO")
    resp = answer_13dg144_question(db, "¿qué Form 144 hay de ASTS?")
    assert "Vendedor ASTS" in resp.answer
    assert "Vendedor KO" not in resp.answer


def test_144_orden_fecha_descendente(db):
    _144(db, seller_name="Antiguo", filing_date="2026-01-01", accession_number="a1")
    _144(db, seller_name="Reciente", filing_date="2026-11-01", accession_number="a2")
    resp = answer_13dg144_question(db, "¿qué Form 144 hay de ASTS?")
    cuerpo = [line for line in resp.answer.splitlines() if line.startswith("- ")]
    assert cuerpo[0].startswith("- Reciente")
    assert cuerpo[1].startswith("- Antiguo")


def test_144_sin_fecha_presentacion_sale_nd(db):
    _144(db, filing_date=None, approx_sale_date="2026-12-15")
    resp = answer_13dg144_question(db, "¿qué Form 144 hay de ASTS?")
    assert "Presentado el N/D" in resp.answer
    assert "fecha declarada por el filer: 2026-12-15" in resp.answer
    assert "Presentado el 2026-12-15" not in resp.answer


def test_144_solo_mi_tenant(db):
    db.info["tenant_id"] = 2
    _144(db, tenant=2, seller_name="Vendedor Ajeno")
    db.info["tenant_id"] = 1
    resp = answer_13dg144_question(db, "¿qué Form 144 hay de ASTS?")
    assert "Vendedor Ajeno" not in resp.answer


# --- ambas secciones + inglés + wiring ---------------------------------------


def test_pregunta_con_ambas_secciones(db):
    _dg(db)
    _144(db)
    resp = answer_13dg144_question(db, "¿qué 13D y Form 144 tiene ASTS?")
    assert "Titulares por encima del 5 %" in resp.answer
    assert "Avisos Form 144" in resp.answer


def test_respuesta_en_ingles(db, monkeypatch):
    monkeypatch.setattr(tool, "_english", lambda: True)
    _dg(db)
    _144(db)
    resp = answer_13dg144_question(db, "who crossed 5% in ASTS and any Form 144?")
    assert "Holders above 5% as filed" in resp.answer
    assert "PROPOSED sales, not executed ones" in resp.answer
    assert "7.25 % of the class" in resp.answer
    assert "sale date stated by the filer: 2026-12-15" in resp.answer


def test_chat_responde_13dg_sin_llm(db):
    _dg(db)
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(
            db, "¿quién ha cruzado el 5% en ASTS?", "portfolio", None, use_jev=False
        )
    )
    assert "Titulares por encima del 5 %" in response.answer
    assert response.llm_trace["path"] == "13dg144"
    assert response.llm_trace["provider_calls"] == 0


def test_wiring_excepcion_hace_rollback_con_sesion_sucia(db, monkeypatch):
    def roto(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(tool, "answer_13dg144_question", roto)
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
            db, "¿quién ha cruzado el 5% en ASTS?", "portfolio", None, use_jev=False
        )
    )
    assert response is not None
    assert rollbacks, "el wiring no hizo rollback"
    assert db.query(Company).filter_by(ticker="DIRTY").count() == 0


def test_144_null_fecha_no_va_primero(db):
    _144(db, seller_name="Sin fecha", filing_date=None, accession_number="n1")
    _144(db, seller_name="Con fecha", filing_date="2026-01-01", accession_number="n2")
    resp = answer_13dg144_question(db, "¿qué Form 144 hay de ASTS?")
    cuerpo = [line for line in resp.answer.splitlines() if line.startswith("- ")]
    assert cuerpo[0].startswith("- Con fecha")


def test_13dg_null_fecha_no_va_primero(db):
    _dg(db, holder_name="Sin fecha", filing_date=None, accession_number="n3")
    _dg(db, holder_name="Con fecha", filing_date="2026-01-01", accession_number="n4")
    resp = answer_13dg144_question(db, "¿quién ha cruzado el 5% en ASTS?")
    cuerpo = [line for line in resp.answer.splitlines() if line.startswith("- ")]
    assert cuerpo[0].startswith("- Con fecha")


def test_144_enmienda_etiquetada(db):
    _144(db, is_amendment=True)
    resp = answer_13dg144_question(db, "¿qué Form 144 hay de ASTS?")
    assert "(144/A)" in resp.answer


def test_maximo_5_filas(db):
    for i in range(7):
        _dg(db, accession_number=f"a{i}", holder_name=f"F{i:02d}", filing_date=f"2026-11-{10 + i:02d}")
    resp = answer_13dg144_question(db, "¿quién ha cruzado el 5% en ASTS?")
    assert "F06" in resp.answer  # los 5 más recientes
    assert "F02" in resp.answer
    assert "F01" not in resp.answer and "F00" not in resp.answer
