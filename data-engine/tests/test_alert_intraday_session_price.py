"""Variación intradía: la sesión en curso no se evalúa con el cierre de ayer.

Caso genérico: un valor sube +11 % durante la sesión de hoy, pero aún no
hay fila de hoy en ``market_prices`` (el spot no llegó). La frescura de
24 h marcaba el cierre de ayer como «fresh», así que la regla de
``price_change`` comparaba ayer contra anteayer, no disparaba y la
tarjeta decía «evaluada» sin motivo. Ahora declara
``skipped_awaiting_session_price`` hasta que llega el precio de la
sesión, y las empresas con alerta activa entran en el refresco
intradía de 15 min que trae ese precio (ver test del worker).
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import app.services.alert_rule_service as ars
from app.models.entities import Base, Company, MarketPrice, ResearchAlert
from app.services.alert_rule_service import AlertRuleService, awaiting_session_price

# Jueves 2026-12-17, 12:39 ET: sesión US en curso.
IN_SESSION = datetime(2026, 12, 17, 17, 39, tzinfo=UTC)
# Mismo día 08:00 ET: aún no abrió.
PRE_OPEN = datetime(2026, 12, 17, 13, 0, tzinfo=UTC)


def test_awaiting_when_session_open_and_latest_is_yesterday():
    assert awaiting_session_price("GENX", date(2026, 12, 16), IN_SESSION) == date(2026, 12, 17)


def test_not_awaiting_before_open_last_close_is_current():
    assert awaiting_session_price("GENX", date(2026, 12, 16), PRE_OPEN) is None


def test_not_awaiting_when_today_price_already_stored():
    assert awaiting_session_price("GENX", date(2026, 12, 17), IN_SESSION) is None


def test_not_awaiting_on_weekend_with_friday_close():
    saturday = datetime(2026, 12, 19, 17, 0, tzinfo=UTC)
    assert awaiting_session_price("GENX", date(2026, 12, 18), saturday) is None


def test_unknown_exchange_never_guesses():
    assert awaiting_session_price("GENX.XX", date(2026, 12, 16), IN_SESSION) is None
    assert awaiting_session_price(None, date(2026, 12, 16), IN_SESSION) is None


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db):
    company = Company(
        ticker="GENX", name="Generic Co", exchange="NASDAQ", currency="USD",
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _price(db, company, *, day, close, source="yfinance"):
    db.add(MarketPrice(
        company_id=company.id, date=day, open=Decimal(close),
        high=Decimal(close), low=Decimal(close), close=Decimal(close),
        adj_close=Decimal(close), quote_currency="USD", source=source,
    ))
    db.commit()


def test_price_change_waits_for_today_spot_instead_of_evaluating_yesterday(db, monkeypatch):
    company = _company(db)
    today = date.today()
    # Ayer plano: si el motor evaluara ayer contra anteayer no dispararía
    # y diría «evaluada/fresh» pese al movimiento de hoy sin fila guardada.
    _price(db, company, day=today - timedelta(days=2), close="100")
    _price(db, company, day=today - timedelta(days=1), close="100")
    monkeypatch.setattr(
        ars, "awaiting_session_price", lambda ticker, latest, now: today
    )
    # Determinista cualquier día/hora de ejecución: el cierre de ayer no
    # es «stale» (esa rama ya tiene su test); aquí manda la espera.
    monkeypatch.setattr(ars, "close_is_stale", lambda *a, **k: False)
    rule = AlertRuleService().create(
        db, company, rule_type="price_change", operator=">", value=5
    )

    result = AlertRuleService().evaluate(db, rule)

    assert result["status"] == "skipped_awaiting_session_price"
    assert result["matched"] is False
    assert result["observed"] is None
    assert result["observation"]["status"] == "awaiting_session_price"
    assert result["observation"]["session_date"] == today.isoformat()
    assert db.query(ResearchAlert).count() == 0


def test_price_change_fires_on_today_spot(db, monkeypatch):
    company = _company(db)
    today = date.today()
    _price(db, company, day=today - timedelta(days=1), close="100")
    # Spot intradía de hoy +11 % (sin adj_close: foto, no cierre oficial).
    db.add(MarketPrice(
        company_id=company.id, date=today, open=Decimal("111"),
        high=Decimal("111"), low=Decimal("111"), close=Decimal("111"),
        adj_close=None, quote_currency="USD", source="yahoo_finance_intraday",
    ))
    db.commit()
    monkeypatch.setattr(ars, "awaiting_session_price", lambda *a: None)
    rule = AlertRuleService().create(
        db, company, rule_type="price_change", operator=">", value=5
    )

    result = AlertRuleService().evaluate(db, rule)

    assert result["status"] == "triggered"
    assert Decimal(result["observed"]) == Decimal("11")
    assert db.query(ResearchAlert).count() == 1
