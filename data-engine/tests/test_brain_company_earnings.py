"""Fecha de resultados por empresa nombrada: solo lo guardado en earnings_dates, con fuente y estado."""
import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.local_date import local_today
from app.models import Company, EarningsDate
from app.models.entities import Base
from app.services.chat_service import ChatService


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session


def _co(db, ticker="ASTS", name="AST SpaceMobile"):
    row = Company(ticker=ticker, name=name, currency="USD", exchange="NASDAQ",
                  company_type="operating", valuation_model="unassigned")
    db.add(row)
    db.flush()
    return row


def _date(db, ticker="ASTS", days=10, confirmed=False, source="yahoo", label="Yahoo Finance",
          age_days=0, session=None, url=None):
    day = local_today() + timedelta(days=days)
    db.add(EarningsDate(ticker=ticker, event_date=day, confirmed=confirmed, source=source,
                        source_label=label, source_url=url, session=session,
                        fetched_at=datetime.now(UTC) - timedelta(days=age_days)))
    db.flush()
    return day


def ask(db, q):
    return asyncio.run(ChatService().answer(db, q, "portfolio", None))


def test_estimated_date_says_estimated_with_source_label(db):
    _co(db)
    _date(db, confirmed=False, label="Yahoo Finance")
    r = ask(db, "¿cuándo presenta resultados ASTS?")
    assert r.llm_trace["path"] == "company_earnings_date"
    assert "fecha estimada" in r.answer and "fecha confirmada" not in r.answer
    assert "Yahoo Finance" in r.answer and "guardado el" in r.answer
    assert r.sources and r.sources[0]["type"] == "earnings_date"


def test_confirmed_date_and_session(db):
    _co(db)
    _date(db, confirmed=True, session="after_market", label="NASDAQ")
    r = ask(db, "¿cuándo presenta resultados ASTS?")
    assert "fecha confirmada" in r.answer and "tras el cierre" in r.answer


def test_unknown_confirmation_is_not_claimed(db):
    _co(db)
    _date(db, confirmed=None, label="NASDAQ")
    r = ask(db, "¿cuándo presenta resultados ASTS?")
    assert "no indica si está confirmada" in r.answer
    assert "fecha confirmada" not in r.answer and "fecha estimada" not in r.answer


def test_no_saved_date_says_so_without_inventing(db):
    _co(db)
    r = ask(db, "¿cuándo presenta resultados ASTS?")
    assert "No tengo guardada una fecha de resultados" in r.answer
    assert "No he consultado el proveedor en directo" in r.answer
    assert r.sources == []
    assert "ingiere" not in r.answer


def test_stale_date_is_flagged_with_capture_date(db):
    _co(db)
    _date(db, age_days=5)
    r = ask(db, "¿cuándo presenta resultados ASTS?")
    assert "más de 3 días sin renovarse" in r.answer


def test_fresh_date_has_no_stale_warning(db):
    _co(db)
    _date(db, age_days=0)
    assert "sin renovarse" not in ask(db, "¿cuándo presenta resultados ASTS?").answer


def test_past_date_is_not_offered_as_next(db):
    _co(db)
    _date(db, days=-5, confirmed=True)
    r = ask(db, "¿cuándo presenta resultados ASTS?")
    assert "No tengo guardada una fecha de resultados" in r.answer


def test_other_ticker_dates_not_used(db):
    _co(db)
    _co(db, "NVDA", "NVIDIA Corporation")
    _date(db, ticker="NVDA", label="NASDAQ")
    r = ask(db, "¿cuándo presenta resultados ASTS?")
    assert "No tengo guardada una fecha de resultados" in r.answer


def test_manual_row_wins_over_earlier_auto_row(db):
    _co(db)
    _date(db, days=5, label="Yahoo Finance")
    _date(db, days=12, source="manual", label="Relaciones con inversores", confirmed=True,
          url="https://example.com/ir")
    r = ask(db, "¿cuándo presenta resultados ASTS?")
    assert "Relaciones con inversores" in r.answer
    assert r.sources[0]["url"] == "https://example.com/ir"


def test_english_question_answers_in_english(db, monkeypatch):
    from app.services import brain_data_tools

    monkeypatch.setattr(brain_data_tools, "_english", lambda: True)
    _co(db)
    _date(db, confirmed=False)
    r = ask(db, "when does ASTS report earnings")
    assert "estimated date" in r.answer and "Source: Yahoo Finance" in r.answer


def test_portfolio_wording_keeps_portfolio_route(db):
    _co(db)
    _date(db)
    r = ask(db, "¿cuándo presentan resultados mis empresas ASTS?")
    assert (r.llm_trace or {}).get("path") != "company_earnings_date"


def test_fresh_row_preferred_over_earlier_stale_row(db):
    _co(db)
    _date(db, days=4, label="Fuente vieja", age_days=6)
    _date(db, days=9, label="Fuente nueva", age_days=0)
    r = ask(db, "¿cuándo presenta resultados ASTS?")
    assert "Fuente nueva" in r.answer and "Fuente vieja" not in r.answer
    assert "sin renovarse" not in r.answer


def test_found_answer_states_it_is_not_live(db):
    _co(db)
    _date(db)
    assert "no he consultado el proveedor en directo" in ask(db, "¿cuándo presenta resultados ASTS?").answer
