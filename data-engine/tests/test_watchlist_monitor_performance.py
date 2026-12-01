"""Rentabilidad 1M/1A y máximo de 52 semanas del monitor (cierres propios).

La ruta es la única fuente por símbolo: si falta el cierre base, la unidad de
cotización cambia o hay un split dentro del periodo, el porcentaje va a None.
Nunca se rellena con otra fuente ni con un tramo de otro periodo.
"""
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes import watchlist
from app.models import Company, CorporateAction, MarketPrice
from app.models.entities import Base


def _session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return Session(engine)


def _company(
    db: Session,
    ticker: str,
    prices: list[tuple[int, Decimal | int, str]],
    splits: list[tuple[int, Decimal]] = (),
) -> None:
    today = date.today()
    company = Company(
        ticker=ticker, name=ticker, exchange="NYSE", currency="USD",
        company_type="listed", valuation_model="dcf",
    )
    db.add(company)
    db.flush()
    for days_ago, close, quote_currency in prices:
        db.add(MarketPrice(
            company_id=company.id, date=today - timedelta(days=days_ago),
            close=close, quote_currency=quote_currency,
        ))
    for days_ago, ratio in splits:
        db.add(CorporateAction(
            company_id=company.id, action_type="split",
            effective_date=today - timedelta(days=days_ago), ratio=ratio,
        ))
    db.commit()


def _row(db: Session, ticker: str) -> dict:
    return watchlist.watchlist_monitor(tickers=ticker, db=db)["items"][ticker]


def test_returns_and_high_come_from_own_closes():
    db = _session()
    try:
        _company(db, "PERF", [
            (365, 50, "USD"), (30, 80, "USD"), (10, 90, "USD"), (0, 100, "USD"),
        ])
        row = _row(db, "PERF")
        assert row["last_close"] == 100
        assert row["change_1m_pct"] == 25.0  # 100 / 80 - 1
        assert row["change_1y_pct"] == 100.0  # 100 / 50 - 1
        assert row["high_52w"] == 100.0
        assert row["high_52w_date"] == date.today().isoformat()
        assert row["low_52w"] == 50.0
    finally:
        db.close()


def test_missing_base_close_is_nd_not_a_borrowed_period():
    db = _session()
    try:
        # Solo hay un cierre reciente: no existe base de 1M ni de 1A cerca del
        # corte y el porcentaje debe quedar en None.
        _company(db, "SHORT", [(3, 20, "USD"), (0, 25, "USD")])
        row = _row(db, "SHORT")
        assert row["change_1m_pct"] is None
        assert row["change_1y_pct"] is None
        assert row["high_52w"] == 25.0
    finally:
        db.close()


def test_split_inside_period_hides_returns_and_resets_the_range():
    db = _session()
    try:
        _company(db, "SPLIT", [
            (365, 10, "USD"), (30, 40, "USD"), (5, 20, "USD"), (0, 25, "USD"),
        ], splits=[(5, Decimal("0.5"))])
        row = _row(db, "SPLIT")
        # Bases en otra escala de acciones: N/D, nunca -37,5 % ni +150 %.
        assert row["change_1m_pct"] is None
        assert row["change_1y_pct"] is None
        # El rango solo cuenta cierres desde el split (20 y 25).
        assert row["low_52w"] == 20.0
        assert row["high_52w"] == 25.0
    finally:
        db.close()


def test_quote_unit_change_hides_returns():
    db = _session()
    try:
        # Londres: el cierre base viene en peniques y el último en libras. El
        # cociente no significa nada sin convertir, así que N/D.
        _company(db, "UNIT", [
            (365, 50, "GBp"), (30, 80, "GBp"), (0, 100, "GBP"),
        ])
        row = _row(db, "UNIT")
        assert row["change_1m_pct"] is None
        assert row["change_1y_pct"] is None
        assert row["high_52w"] == 100.0
    finally:
        db.close()
