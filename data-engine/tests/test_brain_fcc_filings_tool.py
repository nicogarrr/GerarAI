"""Presentaciones FCC del Cerebro (fase 1 ECFS): solo lo guardado, veracidad.

Regla central: una presentación NO es una aprobación. Solo ORDER / DECISION
/ AUTHORIZATION se presenta como decisión de la FCC; todo lo demás se
etiqueta «presentación, no aprobación». El mapeo ticker -> filer es
explícito: sin mapeo, hueco declarado.
"""

import asyncio
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Company
from app.models.entities import Base
from app.models.fcc_filing import FccFiling
from app.services import brain_fcc_filings_tool as tool
from app.services.brain_fcc_filings_tool import answer_fcc_filings_question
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
        session.add(
            Company(
                ticker="MSFT",
                name="Microsoft",
                exchange="NASDAQ",
                currency="USD",
                company_type="operating",
                valuation_model="unassigned",
            )
        )
        session.commit()
        yield session


_SEQ = [0]


def _filing(db, tenant=1, **over):
    _SEQ[0] += 1
    row = FccFiling(
        tenant_id=tenant,
        company_id=over.get("company_id"),
        ticker=over.get("ticker", "ASTS"),
        source="ecfs",
        submission_id=over.get("submission_id", f"11129000{_SEQ[0]}"),
        filer_name=over.get("filer_name", "AST & Science, LLC"),
        title=over.get("title"),
        filing_type=over.get("filing_type", "COMMENT"),
        proceeding=over.get("proceeding", "25-306"),
        file_number=over.get("file_number"),
        date_received=over.get("date_received", datetime(2026, 11, 25, 12, 0, tzinfo=UTC)),
        url=over.get("url", f"https://www.fcc.gov/ecfs/filing/11129000{_SEQ[0]}"),
        is_decision=over.get("is_decision", False),
        raw=over.get("raw", {}),
        dedupe_key=over.get("dedupe_key", f"dk-{_SEQ[0]}"),
    )
    prev = db.info.get("tenant_id")
    if tenant != prev:
        db.info["tenant_id"] = tenant
    db.add(row)
    db.commit()
    if tenant != prev:
        db.info["tenant_id"] = prev
    return row


# --- routing ---------------------------------------------------------------


def test_sin_compania_devuelve_none(db):
    assert answer_fcc_filings_question(db, "qué filings de la FCC hay") is None


def test_concepto_devuelve_none(db):
    assert answer_fcc_filings_question(db, "¿qué es la FCC?") is None
    assert answer_fcc_filings_question(db, "what is the FCC?") is None


def test_concepto_con_compania_devuelve_none(db):
    # Pregunta de concepto aunque nombre a una compañía: no es su tool.
    assert answer_fcc_filings_question(db, "¿qué significa la FCC para ASTS?") is None
    assert answer_fcc_filings_question(db, "what is the FCC for ASTS?") is None


def test_dos_companias_devuelve_none(db):
    assert answer_fcc_filings_question(db, "filings de la FCC de ASTS y MSFT") is None


def test_sin_palabra_fcc_devuelve_none(db):
    assert answer_fcc_filings_question(db, "dame el precio de ASTS") is None


# --- contenido -------------------------------------------------------------


def test_presentacion_no_es_aprobacion(db):
    _filing(db)
    resp = answer_fcc_filings_question(db, "filings de la FCC de ASTS")
    assert resp is not None and resp.confidence == 0.85
    assert "presentación, no aprobación" in resp.answer
    assert "aprobado" not in resp.answer
    assert "25-306" in resp.answer
    assert resp.sources and "fcc.gov/ecfs/filing/" in resp.sources[0]["url"]


def test_decision_de_la_fcc(db):
    _filing(db, filing_type="ORDER", is_decision=True)
    resp = answer_fcc_filings_question(db, "filings de la FCC de ASTS")
    assert "decisión de la FCC" in resp.answer
    assert "presentación, no aprobación" not in resp.answer


def test_fecha_ausente_declarada(db):
    _filing(db, date_received=None)
    resp = answer_fcc_filings_question(db, "filings de la FCC de ASTS")
    assert "N/D" in resp.answer


def test_orden_descendente_por_fecha(db):
    _filing(
        db,
        submission_id="1001",
        dedupe_key="dk-a",
        date_received=datetime(2026, 1, 10, tzinfo=UTC),
        proceeding="10-001",
    )
    _filing(
        db,
        submission_id="1002",
        dedupe_key="dk-b",
        date_received=datetime(2026, 12, 1, tzinfo=UTC),
        proceeding="12-002",
    )
    _filing(
        db,
        submission_id="1003",
        dedupe_key="dk-c",
        date_received=datetime(2026, 6, 15, tzinfo=UTC),
        proceeding="06-003",
    )
    resp = answer_fcc_filings_question(db, "filings de la FCC de ASTS")
    pos_12 = resp.answer.index("12-002")
    pos_06 = resp.answer.index("06-003")
    pos_01 = resp.answer.index("10-001")
    assert pos_12 < pos_06 < pos_01


def test_maximo_cinco_filas(db):
    for i in range(7):
        _filing(
            db,
            submission_id=f"200{i}",
            dedupe_key=f"dk-{i}",
            date_received=datetime(2026, 1, i + 1, tzinfo=UTC),
        )
    resp = answer_fcc_filings_question(db, "filings de la FCC de ASTS")
    assert resp.answer.count("\n- ") == 5


def test_sin_filas_hueco_declarado(db):
    resp = answer_fcc_filings_question(db, "filings de la FCC de ASTS")
    assert resp is not None
    assert resp.insufficient_data is True and resp.confidence == 0.2
    assert "hueco declarado" in resp.answer


def test_ticker_sin_mapeo_hueco_declarado(db):
    resp = answer_fcc_filings_question(db, "filings de la FCC de MSFT")
    assert resp is not None
    assert resp.insufficient_data is True and resp.confidence == 0.2
    assert "no lo adivino" in resp.answer


def test_no_mezcla_otro_tenant(db):
    _filing(db, tenant=2, proceeding="99-999")
    resp = answer_fcc_filings_question(db, "filings de la FCC de ASTS")
    assert resp.insufficient_data is True
    assert "99-999" not in resp.answer


def test_icfs_declarado_como_fase_2(db):
    _filing(db)
    resp = answer_fcc_filings_question(db, "filings de la FCC de ASTS")
    assert "ICFS" in resp.answer and "fase 2" in resp.answer


def test_estado_en_la_respuesta(db):
    _filing(db)
    resp = answer_fcc_filings_question(db, "filings de la FCC de ASTS")
    assert "Último documento guardado" in resp.answer


def test_ingles(db, monkeypatch):
    monkeypatch.setattr(tool, "_english", lambda: True)
    _filing(db)
    resp = answer_fcc_filings_question(db, "FCC filings of ASTS")
    assert "filing, not a grant" in resp.answer
    assert "gap" not in resp.answer


def test_ingles_sin_filas_hueco(db, monkeypatch):
    monkeypatch.setattr(tool, "_english", lambda: True)
    resp = answer_fcc_filings_question(db, "FCC filings of ASTS")
    assert "gap declared" in resp.answer
    assert "ingest" not in resp.answer


# --- wiring ----------------------------------------------------------------


def _chat_answer(db, question):
    return asyncio.run(ChatService(_LLMCaido()).answer(db, question, "portfolio", None, use_jev=False))


def test_wiring_chat_sin_llm(db):
    _filing(db)
    resp = _chat_answer(db, "filings de la FCC de ASTS")
    assert "presentación, no aprobación" in resp.answer


def test_wiring_sesion_sucia_no_rompe_chat(db, monkeypatch):
    """Convención hermana: sesión sucia + conteo de rollbacks + la fila sucia
    no se cuela + la sesión sigue sirviendo otra pregunta."""
    _filing(db)
    rollbacks = []
    original_rollback = db.rollback
    monkeypatch.setattr(db, "rollback", lambda: (rollbacks.append(1), original_rollback()))

    def boom(db_, q, page_company=None):
        db_.add(
            Company(
                ticker="DIRTY",
                name="DIRTY",
                exchange="X",
                currency="USD",
                company_type="operating",
                valuation_model="unassigned",
            )
        )
        raise RuntimeError("tabla rota")

    monkeypatch.setattr(tool, "answer_fcc_filings_question", boom)
    resp = _chat_answer(db, "filings de la FCC de ASTS")
    assert resp is not None and resp.answer
    assert rollbacks, "el wiring debe hacer rollback cuando el tool rompe la sesión"
    assert db.query(Company).filter(Company.ticker == "DIRTY").count() == 0

    monkeypatch.undo()  # devolver el tool real antes de la segunda pregunta
    resp2 = _chat_answer(db, "filings de la FCC de ASTS")
    assert "presentación, no aprobación" in resp2.answer
