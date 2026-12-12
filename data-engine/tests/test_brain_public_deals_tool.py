"""Tool Cerebro de Public Deals: tras flag, con cita, sin corpus."""

from datetime import date
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models.public_deal import PublicDeal
from app.services.brain_public_deals_tool import answer_public_deals_question


def _db():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    db.add(PublicDeal(
        dedupe_key="a" * 64, target_name="Ejemplo Bio", target_ticker="AYTU",
        cash_price=Decimal("2.70"), currency="USD", announced_on=date(2026, 12, 1),
        status="anunciado", completeness="completo", missing=[], conditions=[],
        sources=[{"url": "https://www.sec.gov/Archives/edgar/data/1/x.htm",
                  "quote": "$2.70 per share in cash"}],
    ))
    db.commit()
    return db


def test_flag_apagado_chat_intacto(monkeypatch):
    monkeypatch.delenv("PUBLIC_DEALS_ENABLED", raising=False)
    assert answer_public_deals_question(_db(), "¿qué public deals hay?") is None


def test_flag_encendido_responde_con_cita(monkeypatch):
    monkeypatch.setenv("PUBLIC_DEALS_ENABLED", "true")
    answer = answer_public_deals_question(_db(), "¿qué deals de fusión en efectivo hay?")
    assert answer is not None
    assert "AYTU" in answer.answer
    assert "2,70" in answer.answer
    assert "no asesoramiento" in answer.answer
    assert answer.sources and answer.sources[0]["url"].startswith("https://www.sec.gov/")


def test_concepto_no_entra(monkeypatch):
    monkeypatch.setenv("PUBLIC_DEALS_ENABLED", "true")
    assert answer_public_deals_question(
        _db(), "¿qué es el merger arbitrage?") is None
    assert answer_public_deals_question(_db(), "¿cómo va Apple?") is None
