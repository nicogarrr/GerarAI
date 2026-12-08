"""Consenso de analistas por empresa nombrada: solo el snapshot guardado, con atribucion y fecha."""
import asyncio
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import AnalystConsensusSnapshot, Company
from app.models.entities import Base
from app.services.chat_service import ChatService
from app.services.consensus_snapshots import PERSONAL_USE_TENANT_ID

ASK = "¿cuál es el consenso de analistas de ASTS?"


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = PERSONAL_USE_TENANT_ID
        yield session


def _co(db, ticker="ASTS", name="AST SpaceMobile"):
    row = Company(ticker=ticker, name=name, currency="USD", exchange="NASDAQ",
                  company_type="operating", valuation_model="unassigned")
    db.add(row)
    db.flush()
    return row


def _snap(db, company, period=date(2026, 11, 1), tenant=PERSONAL_USE_TENANT_ID, **counts):
    base = dict(strong_buy=2, buy=5, hold=3, sell=1, strong_sell=0)
    base.update(counts)
    row = AnalystConsensusSnapshot(tenant_id=tenant, company_id=company.id, period=period, **base)
    db.add(row)
    db.flush()
    row.created_at = datetime(2026, 12, 5, 7, 5, tzinfo=UTC)
    db.flush()
    return row


def ask(db, q=ASK):
    return asyncio.run(ChatService().answer(db, q, "portfolio", None))


def test_counts_with_attribution_period_and_capture_date(db):
    _snap(db, _co(db))
    r = ask(db)
    assert r.llm_trace["path"] == "company_consensus"
    assert "2 compra fuerte, 5 compra, 3 mantener, 1 venta, 0 venta fuerte" in r.answer
    assert "Total: 11 firmas." in r.answer
    assert "Fuente: Finnhub (finnhub.io) - uso personal" in r.answer
    assert "nov 2026" in r.answer and "Guardado el 5 dic 2026" in r.answer
    assert "sin precios objetivo ni estimaciones" in r.answer
    assert "No he consultado el proveedor en directo" in r.answer
    assert r.sources and r.sources[0]["type"] == "analyst_consensus"


def test_no_snapshot_says_so_without_inventing(db):
    _co(db)
    r = ask(db)
    assert "No tengo guardado un consenso de analistas" in r.answer
    assert r.sources == [] and "ingiere" not in r.answer


def test_missing_category_is_not_served_as_zero(db):
    _snap(db, _co(db), strong_sell=None)
    r = ask(db)
    assert "venta fuerte: sin publicar" in r.answer and "0 venta fuerte" not in r.answer
    assert "Total:" not in r.answer


def test_latest_period_wins(db):
    c = _co(db)
    _snap(db, c, period=date(2026, 9, 1), buy=9)
    _snap(db, c, period=date(2026, 11, 1), buy=5)
    r = ask(db)
    assert "5 compra," in r.answer and "9 compra" not in r.answer


def test_unauthorized_tenant_gets_no_data(db):
    c = _co(db)
    db.info["tenant_id"] = 7
    _snap(db, c, tenant=7)
    r = ask(db)
    assert "No tengo guardado un consenso de analistas" in r.answer
    assert "Finnhub" not in r.answer


def test_other_company_snapshot_not_used(db):
    _co(db)
    _snap(db, _co(db, "NVDA", "NVIDIA Corporation"))
    assert "No tengo guardado un consenso" in ask(db).answer


def test_price_target_question_is_not_answered_with_recommendation_counts(db):
    _snap(db, _co(db))
    r = ask(db, "consenso de precio objetivo de ASTS")
    assert (r.llm_trace or {}).get("path") != "company_consensus"


def test_english_question_answers_in_english(db, monkeypatch):
    from app.services import brain_data_tools

    monkeypatch.setattr(brain_data_tools, "_english", lambda: True)
    _snap(db, _co(db))
    r = ask(db, "analyst consensus for ASTS")
    assert "2 strong buy, 5 buy, 3 hold, 1 sell, 0 strong sell" in r.answer
    assert "Saved on Dec 5, 2026" in r.answer and "Recommendation counts only" in r.answer


def test_other_tenant_never_sees_personal_tenant_snapshot(db):
    c = _co(db)
    _snap(db, c)
    db.info["tenant_id"] = 7
    r = ask(db)
    assert "No tengo guardado un consenso de analistas" in r.answer
    assert "Finnhub" not in r.answer and "compra" not in r.answer.replace("No tengo", "")


def test_no_snapshot_says_provider_not_checked(db):
    _co(db)
    assert "No he consultado el proveedor en directo" in ask(db).answer


def test_routing_notas_vs_consenso(db):
    """«Qué dicen los analistas» (notas de firma) va al tool de notas; «consenso
    de analistas» (recuentos guardados) va al tool de consenso. Sin mezclas."""
    _co(db)
    r_notes = ask(db, "¿qué dicen los analistas de ASTS?")
    assert r_notes.llm_trace["path"] == "analyst_notes"
    r_consensus = ask(db)
    assert r_consensus.llm_trace["path"] == "company_consensus"
    assert "nota de analista" not in r_consensus.answer
