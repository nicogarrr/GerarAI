"""Contrato: una ficha Company minima (bolsa UNKNOWN, divisa vacia: la que crea el alta en watchlist) da «sin dato»,
nunca una divisa inventada. Si alguien mete un fallback USD en estas rutas, este test falla."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import Company, CorporateAction, FinancialFact, MarketPrice, Tenant
from app.services.price_units import listing_price, price_unit_factor
from app.services.screener_fundamentals import load_screener_ratios

TODAY = date(2026, 9, 25)


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(
        engine,
        tables=[Tenant.__table__, Company.__table__, FinancialFact.__table__, MarketPrice.__table__, CorporateAction.__table__],
    )
    with Session(engine) as session:
        yield session


def _minimal(db: Session, ticker: str = "ZMIN") -> Company:
    row = Company(ticker=ticker, name=ticker, exchange="UNKNOWN", currency="", sector="Unknown", industry="Unknown",
                  company_type="research_candidate", valuation_model="unassigned")
    db.add(row)
    db.flush()
    return row


def _fact(db, company, metric, value, unit, year=2025):
    db.add(FinancialFact(company_id=company.id, metric=metric, value=Decimal(value), unit=unit, period=f"{year}-12-31:FY",
                         fiscal_year=year, fiscal_quarter="FY", source_type="SEC", is_reported=True))
    db.flush()


def _price(db, company, close="100", quote_currency=None):
    db.add(MarketPrice(company_id=company.id, date=TODAY, close=Decimal(close), adj_close=Decimal(close),
                       source="yahoo", quote_currency=quote_currency))
    db.flush()


def test_price_units_no_cruza_divisas_ni_ignora_la_unidad_declarada(db):
    company = _minimal(db)
    assert price_unit_factor(quote_currency=None, target_currency="EUR", company=company) is None
    assert price_unit_factor(quote_currency="USD", target_currency="EUR", company=company) is None
    # con unidad declarada manda la declarada, no una inventada
    assert listing_price(Decimal("10"), quote_currency="EUR", company=company) == (Decimal("10"), "EUR")
    assert listing_price(Decimal("1000"), quote_currency="GBp", company=company) == (Decimal("10"), "GBP")


def test_screener_sin_divisa_de_ficha_no_calcula_ratios(db):
    company = _minimal(db)
    _price(db, company, "100", quote_currency="USD")
    _fact(db, company, "eps_diluted", "5", "USD/share")
    _fact(db, company, "total_equity", "1000", "USD")
    _fact(db, company, "shares_diluted", "100", "shares")
    _fact(db, company, "net_income", "100", "USD")
    result = load_screener_ratios(db, {"ZMIN"}, today=TODAY)["ZMIN"]
    assert (result["pe"], result["pb"], result["roe"]) == (None, None, None)


def test_pb_sin_divisa_de_ficha_es_none(db):
    from app.services.valuation_metrics_service import _book_value_per_share

    company = _minimal(db)
    _fact(db, company, "total_equity", "1000", "USD")
    _fact(db, company, "shares_diluted", "100", "shares")
    assert _book_value_per_share(db, company, date(2026, 10, 27)) is None


def test_margen_de_seguridad_dice_divisa_no_verificada_y_no_da_numero(db, monkeypatch):
    from app.services import chat_service, fair_value_service

    company = _minimal(db)
    _price(db, company, "100", quote_currency="USD")
    monkeypatch.setattr(fair_value_service, "resolve_fair_values",
                        lambda _db, _companies, **_k: {int(company.id): {"value": 150.0, "label": "valor justo", "source": "motor"}})
    monkeypatch.setattr(chat_service, "_english", lambda: False)
    text = chat_service._company_margin_answer(db, company)
    assert "unverified currency" in text or "divisa" in text.lower()
    assert "%" not in text.replace("margen de seguridad", "")  # sin porcentaje de margen


def test_pb_sin_divisa_de_ficha_ni_unidad_en_los_hechos_es_none(db):
    """Hechos sin unidad contra ficha sin divisa: '' == '' no es una divisa verificada."""
    from app.services.valuation_metrics_service import _book_value_per_share

    company = _minimal(db)
    _fact(db, company, "total_equity", "1000", "")
    _fact(db, company, "shares_diluted", "100", "shares")
    assert _book_value_per_share(db, company, date(2026, 10, 27)) is None
