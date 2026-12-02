"""Sufijo de divisa en el mensaje de alertas (#6273, solo tests).

Solo las alertas de precio (observation.kind == market_price) llevan la divisa
de la empresa; las demas (metricas financieras...) no, y una empresa sin divisa
nunca deja un " None" ni un espacio sobrante en el mensaje.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import set_committed_value
from sqlalchemy.pool import StaticPool

from app.models.entities import Base, Company, FinancialFact, MarketPrice, ResearchAlert
from app.services import alert_rule_service
from app.services.alert_rule_service import AlertRuleService


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session
    engine.dispose()


def _company(db: Session, currency: str | None) -> Company:
    company = Company(
        ticker="AAPL", name="Apple", exchange="NASDAQ", currency=currency, sector="Tech",
        industry="Tech", company_type="holding", valuation_model="unassigned",
        special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    # La columna es NOT NULL en BD: el None solo existe en memoria (empresa sin moneda cargada).
    company.wants_null_currency = currency is None
    return company


def _null_currency_in_memory(company: Company) -> None:
    if getattr(company, "wants_null_currency", False):
        set_committed_value(company, "currency", None)
        assert company.currency is None


def _price_alert(db: Session, company: Company) -> ResearchAlert:
    db.add(MarketPrice(
        company_id=company.id, date=date.today(), open=Decimal("210"), high=Decimal("210"),
        low=Decimal("210"), close=Decimal("210"), adj_close=Decimal("210"), source="Finnhub",
    ))
    db.commit()
    service = AlertRuleService()
    rule = service.create(db, company, rule_type="price_above", operator=">", value=200)
    _null_currency_in_memory(company)
    assert service.evaluate(db, rule)["status"] == "triggered"
    return db.query(ResearchAlert).one()


def _financial_alert(db: Session, company: Company) -> ResearchAlert:
    db.add(FinancialFact(company_id=company.id, metric="revenue", value=Decimal("150"), unit="USD",
                         period="FY", fiscal_year=2023))
    db.commit()
    service = AlertRuleService()
    rule = service.create(db, company, rule_type="price_above", operator=">", value=1)
    rule.target = {"kind": "financial_metric", "metric": "revenue"}
    rule.condition = {"operator": ">", "value": "100"}
    rule.cooldown_seconds = 0
    db.commit()
    _null_currency_in_memory(company)
    assert service.evaluate(db, rule)["status"] == "triggered"
    return db.query(ResearchAlert).one()


@pytest.fixture(params=["es", "en"])
def language(request, monkeypatch):
    monkeypatch.setattr(alert_rule_service, "generation_language", lambda db: request.param)
    return request.param


def _observed_tail(message: str, language: str) -> str:
    marker = "observed value: " if language == "en" else "valor observado: "
    assert marker in message
    return message.split(marker, 1)[1]


def test_price_alert_appends_the_company_currency(db, language):
    alert = _price_alert(db, _company(db, "EUR"))
    assert re.fullmatch(r"[\d.,]+ EUR\)\.", _observed_tail(alert.message, language))


def test_price_alert_uses_each_companys_own_currency(db, language):
    alert = _price_alert(db, _company(db, "JPY"))
    tail = _observed_tail(alert.message, language)
    assert tail.endswith(" JPY).") and "EUR" not in tail and "USD" not in tail


@pytest.mark.parametrize("currency", [None, ""])
def test_company_without_currency_has_no_none_or_dangling_space(db, language, currency):
    alert = _price_alert(db, _company(db, currency))
    assert "None" not in alert.message
    assert re.fullmatch(r"[\d.,]+\)\.", _observed_tail(alert.message, language))
    assert " )" not in alert.message


def test_non_price_alert_never_gets_a_currency_suffix(db, language):
    alert = _financial_alert(db, _company(db, "EUR"))
    assert "EUR" not in alert.message
    assert re.fullmatch(r"[\d.,]+\)\.", _observed_tail(alert.message, language))


@pytest.mark.parametrize("currency", [None, ""])
def test_non_price_alert_without_currency_has_no_none(db, language, currency):
    alert = _financial_alert(db, _company(db, currency))
    assert "None" not in alert.message
    assert re.fullmatch(r"[\d.,]+\)\.", _observed_tail(alert.message, language))
