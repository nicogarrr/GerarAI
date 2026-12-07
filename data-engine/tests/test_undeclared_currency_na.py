"""Una empresa sin divisa declarada (ficha minima del alta en watchlist) sale como N/D con motivo, no como '' ni como USD inventado."""
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import Company, MarketPrice
from app.services import market_change

DAY = date(2026, 10, 30)  # viernes


def _company(db: Session, ticker: str, currency: str) -> Company:
    company = Company(ticker=ticker, name=f"{ticker} Co", exchange="UNKNOWN" if not currency else "NASDAQ", currency=currency,
                      sector="Test", industry="Test", company_type="standard", valuation_model="standard_dcf",
                      special_sources=[], special_risks=[], factor_tags=[])
    db.add(company)
    db.flush()
    return company


def _closes(db: Session, company: Company, quote_currency: str | None) -> None:
    for day, close in ((DAY - timedelta(days=1), "100"), (DAY, "110")):
        db.add(MarketPrice(company_id=company.id, date=day, open=Decimal(close), high=Decimal(close), low=Decimal(close),
                           close=Decimal(close), adj_close=Decimal(close), volume=1000, source="yfinance",
                           quote_currency=quote_currency))


@pytest.fixture
def db():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def test_movers_sin_divisa_declarada_es_nd_con_motivo(db, monkeypatch):
    for name, cur, quote in (("NOCCY", "", None), ("DECL", "", "USD"), ("FULL", "USD", None), ("BLANK", "  ", None)):
        _closes(db, _company(db, name, cur), quote)
    db.commit()
    movers, _stale, _day = market_change.compute_session_changes(db)
    by = {row["ticker"]: row for row in movers}
    for name in ("NOCCY", "BLANK"):
        assert by[name]["price"] is None and by[name]["currency"] is None, name
        assert by[name]["price_note"] == "divisa no declarada" and by[name]["change_pct"] is None
    assert by["DECL"]["price"] == 110.0 and by["DECL"]["currency"] == "USD" and "price_note" not in by["DECL"]
    assert by["FULL"]["price"] == 110.0 and by["FULL"]["currency"] == "USD" and "price_note" not in by["FULL"]


def test_snapshot_propicks_no_emite_cadena_vacia_como_divisa():
    from app.models.propick_snapshot import PropickSnapshot  # noqa: F401
    from app.services.propicks_snapshot_service import freeze_monthly_snapshot
    from tests.test_propicks_funnel import _company as funnel_company
    from tests.test_propicks_funnel import _db, _five_good_years, _full_metrics

    with _db() as session:
        c = funnel_company("NOCCY")
        session.add(c)
        session.flush()
        _full_metrics(session, c)
        _five_good_years(session, c)
        c.currency = "  "
        session.add(MarketPrice(company_id=c.id, date=date(2026, 10, 16), close=Decimal("12.5"), volume=10))
        session.commit()
        snap = freeze_monthly_snapshot(session, now=datetime(2026, 10, 19, tzinfo=UTC))
        assert snap is not None
        pick = snap.payload["picks"][0]
        assert pick["ticker"] == "NOCCY"
        assert pick["currency"] is None and pick["currency_note"] == "divisa no declarada"
