"""Rentabilidad 1M/1A y máximo de 52 semanas del monitor (cierres propios).

La ruta es la única fuente por símbolo: si falta el cierre base, la unidad de
cotización cambia o hay un split dentro del periodo, el porcentaje va a None.
Nunca se rellena con otra fuente ni con un tramo de otro periodo.
"""
from datetime import date, timedelta
from decimal import Decimal

import pytest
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
    prices: list[tuple[int, Decimal | int, str | None]],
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


@pytest.mark.parametrize("unknown_unit", [None, "", " "])
def test_unknown_quote_units_on_both_ends_hide_returns(unknown_unit: str | None):
    with _session() as db:
        _company(db, "UNKNOWN", [
            (365, 50, unknown_unit), (30, 80, unknown_unit), (0, 100, unknown_unit),
        ])
        row = _row(db, "UNKNOWN")
        assert row["last_close"] == 100
        assert (row["change_1m_pct"], row["change_1y_pct"]) == (None, None)


# --- veracidad de las bases: holgura 10/14 dias, hueco de meses --------------------

def test_series_with_a_gap_of_months_publishes_no_return():
    db = _session()
    try:
        # Cierres hace 60 dias y 400 dias (hueco de meses en torno a los cortes
        # de 30 y 365 dias): ninguna base cae cerca del corte -> N/D, no un
        # tramo de otro periodo.
        _company(db, "GAP", [(400, 40, "USD"), (60, 70, "USD"), (0, 100, "USD")])
        row = _row(db, "GAP")
        assert row["change_1m_pct"] is None
        assert row["change_1y_pct"] is None
    finally:
        db.close()


def test_base_close_slack_is_10_days_for_1m_and_14_for_1y():
    db = _session()
    try:
        # En el limite (40 y 379 dias) la base vale; un dia mas lejos (41 y 380) no.
        _company(db, "EDGE", [(379, 50, "USD"), (40, 80, "USD"), (0, 100, "USD")])
        row = _row(db, "EDGE")
        assert row["change_1m_pct"] == 25.0
        assert row["change_1y_pct"] == 100.0
        _company(db, "BEYOND", [(380, 50, "USD"), (41, 80, "USD"), (0, 100, "USD")])
        row = _row(db, "BEYOND")
        assert row["change_1m_pct"] is None
        assert row["change_1y_pct"] is None
    finally:
        db.close()


# --- split el mismo dia del cierre base -------------------------------------------

def test_split_on_the_base_close_day_keeps_the_return():
    db = _session()
    try:
        # El cierre de un dia de split ya esta en la escala nueva: la base de 1M
        # (hace 30 dias, el dia efectivo) es comparable y se publica. La de 1A es
        # anterior al split y sigue en N/D.
        _company(db, "SAMEDAY", [
            (365, 50, "USD"), (30, 80, "USD"), (0, 100, "USD"),
        ], splits=[(30, Decimal("2"))])
        row = _row(db, "SAMEDAY")
        assert row["change_1m_pct"] == 25.0
        assert row["change_1y_pct"] is None
        # Un dia antes del cierre base, el split queda fuera del periodo 1M.
        _company(db, "NEXTDAY", [
            (365, 50, "USD"), (30, 80, "USD"), (0, 100, "USD"),
        ], splits=[(29, Decimal("2"))])
        assert _row(db, "NEXTDAY")["change_1m_pct"] is None
    finally:
        db.close()


# --- redondeo y desempate del maximo ----------------------------------------------

def test_returns_are_rounded_to_two_decimals():
    db = _session()
    try:
        _company(db, "ROUND", [(365, 30, "USD"), (30, 30, "USD"), (0, 100, "USD")])
        row = _row(db, "ROUND")
        assert row["change_1m_pct"] == 233.33  # 100 / 30 - 1, no 233.3333
        assert row["change_1y_pct"] == 233.33
    finally:
        db.close()


def test_equal_highs_report_the_earliest_date():
    db = _session()
    try:
        _company(db, "TIE", [(20, 120, "USD"), (10, 120, "USD"), (0, 100, "USD")])
        row = _row(db, "TIE")
        assert row["high_52w"] == 120.0
        assert row["high_52w_date"] == (date.today() - timedelta(days=20)).isoformat()
    finally:
        db.close()
