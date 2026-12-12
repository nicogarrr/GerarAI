"""Cerebro: Public Deals tras flag apagado, con cita al filing y abstencion."""
from __future__ import annotations
from datetime import date
from decimal import Decimal
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app.core.database import Base
from app.models.entities import Company, MarketPrice
from app.models.public_deal import PublicDeal
from app.services.brain_public_deals_tool import answer_public_deals_question, asks_public_deals

@pytest.fixture()
def db(monkeypatch):
    monkeypatch.setenv("PUBLIC_DEALS_ENABLED", "1")
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[PublicDeal.__table__, Company.__table__, MarketPrice.__table__])
    with Session(engine) as s:
        s.add(Company(ticker="ACME", name="Acme", exchange="NASDAQ", currency="USD", company_type="operating", valuation_model="dcf"))
        s.flush()
        cid = s.query(Company).one().id
        s.add(MarketPrice(company_id=cid, date=date(2026,12,11), close=Decimal("39"), quote_currency="USD", source="official_close"))
        s.add(PublicDeal(dedupe_key="x"*64, target_name="Acme", target_ticker="ACME", buyer_name="BuyerCo",
            cash_price=Decimal("41"), currency="USD", announced_on=date(2026,12,1), status="anunciado",
            completeness="completo", missing=[], conditions=[{"kind":"accionistas","status":"pendiente","quote":"q"}],
            sources=[{"form":"8-K","accession":"0001","url":"https://www.sec.gov/x","quote":"$41.00 per share in cash"}],
            pre_announcement_price=Decimal("32.54"), pre_announcement_source="cierre previo"))
        s.commit()
        yield s

def test_flag_apagado_no_roba(db, monkeypatch):
    monkeypatch.delenv("PUBLIC_DEALS_ENABLED", raising=False)
    assert answer_public_deals_question(db, "¿Qué public deals hay?", 1, None) is None

def test_responde_con_spread_condiciones_y_cita(db):
    a = answer_public_deals_question(db, "¿Qué public deals hay abiertos?", 1, None)
    assert a is not None and "ACME" in a.answer and "5,13 %" in a.answer
    assert "accionistas: pendiente" in a.answer and "no asesoramiento" in a.answer
    assert a.sources and a.sources[0]["url"].startswith("https://www.sec.gov/")
    assert a.llm_trace["provider_calls"] == 0

def test_concepto_no_roba_y_sin_deals_abstencion(db):
    assert not asks_public_deals("¿Qué es el merger arbitrage?")
    assert answer_public_deals_question(db, "precio de ACME", 1, None) is None
    db.query(PublicDeal).delete(); db.commit()
    a = answer_public_deals_question(db, "public deals", 1, None)
    assert a is not None and "no doy ningún spread" in a.answer
