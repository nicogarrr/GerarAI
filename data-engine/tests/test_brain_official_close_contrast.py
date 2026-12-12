"""Yahoo en vivo vs cierre oficial de Cartera: contraste tras flag."""

from datetime import date
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import Company, MarketPrice
from app.services.brain_live_tools import official_close_contrast
from app.services.extended_quote_service import ExtendedQuote


def _db(with_close=True):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    company = Company(ticker="AAPL", name="Apple", exchange="NASDAQ",
                      currency="USD", sector="Tech", industry="Test",
                      company_type="standard", valuation_model="standard_dcf")
    db.add(company)
    db.flush()
    if with_close:
        db.add(MarketPrice(company_id=company.id, date=date(2026, 12, 11),
                           close=Decimal("100"), source="yfinance",
                           quote_currency="USD"))
        # Una foto intradia posterior no es el cierre oficial.
        db.add(MarketPrice(company_id=company.id, date=date(2026, 12, 12),
                           close=Decimal("999"), source="finnhub",
                           quote_currency="USD"))
    db.commit()
    return db, company


def _quote(price=102.0):
    return ExtendedQuote(ticker="AAPL", price=price, currency="USD",
                         fetched_at=1, session="regular")


def test_flag_apagado_no_cambia_respuesta(monkeypatch):
    monkeypatch.delenv("BRAIN_OFFICIAL_CLOSE_CONTRAST_ENABLED", raising=False)
    db, company = _db()
    assert official_close_contrast(db, company, _quote(), False) is None


def test_flag_encendido_muestra_cierre_oficial_y_divergencia(monkeypatch):
    monkeypatch.setenv("BRAIN_OFFICIAL_CLOSE_CONTRAST_ENABLED", "true")
    db, company = _db()
    text = official_close_contrast(db, company, _quote(), False)
    assert text is not None
    assert "Cartera" in text
    assert "2026-12-11" in text  # el oficial, no la foto intradia
    assert "+2,00 %" in text


def test_sin_cierre_guardado_se_declara(monkeypatch):
    monkeypatch.setenv("BRAIN_OFFICIAL_CLOSE_CONTRAST_ENABLED", "true")
    db, company = _db(with_close=False)
    text = official_close_contrast(db, company, _quote(), False)
    assert text is not None and "ninguno" in text
