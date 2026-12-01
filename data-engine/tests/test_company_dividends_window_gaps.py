"""Bordes de ``_company_dividends`` (#6168): ventana de 5 anos, frecuencia de 12
meses, orden de inciertos, ultima descarga y aislamiento por tenant."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.api.routes import companies as route
from app.core.database import Base, _scope_tenant_queries
from app.models import Company, DividendRecord, Tenant

AS_OF = date(2026, 12, 1)


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setattr(route, "local_today", lambda *a, **k: AS_OF)
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    tenants = [Tenant(external_id="t1", name="t1"), Tenant(external_id="t2", name="t2")]
    session.add_all(tenants)
    session.add(Company(ticker="DVD", name="Dvd", exchange="NASDAQ", currency="USD",
                        sector="T", industry="T", company_type="stock", valuation_model="dcf"))
    session.commit()
    session.info["tenant_id"] = tenants[0].id
    session.info["other_tenant_id"] = tenants[1].id
    yield session
    session.close()
    engine.dispose()


@pytest.fixture
def explicit_scope_only():
    """Sin el listener global: solo el predicado explicito de la ruta separa tenants."""
    event.remove(Session, "do_orm_execute", _scope_tenant_queries)
    try:
        yield
    finally:
        event.listen(Session, "do_orm_execute", _scope_tenant_queries)


def _company(db):
    return db.query(Company).filter(Company.ticker == "DVD").one()


def _add(db, days_ago, amount="1.0", *, source="fmp", fetched=None, tenant_key="tenant_id"):
    current = db.info["tenant_id"]
    db.info["tenant_id"] = db.info[tenant_key]
    db.add(DividendRecord(
        company_id=_company(db).id, ex_date=AS_OF - timedelta(days=days_ago),
        amount=Decimal(amount), currency="USD", source=source, fetched_at=fetched,
    ))
    db.commit()
    db.info["tenant_id"] = current


def _out(db):
    return route._company_dividends(db, _company(db))


# --- ventana de 5 anos ---------------------------------------------------------

def test_history_window_is_five_years_inclusive_up_to_as_of(db):
    for days in (1826, 1825, 1460, 0):
        _add(db, days)
    # fecha futura: fuera por el limite superior
    _add(db, -1)
    out = _out(db)
    assert out.desde == AS_OF - timedelta(days=1825) and out.hasta == AS_OF
    got = sorted((AS_OF - r.ex_date).days for r in out.records)
    assert got == [0, 1460, 1825]  # 1826 fuera; 1825 y hoy dentro; 1460 no es el corte


# --- frecuencia: 12 meses completos ---------------------------------------------

def test_frequency_needs_history_reaching_the_12_month_cutoff(db):
    # La fila mas antigua cae EXACTAMENTE en el corte (hoy - 365): cubre los 12
    # meses, pero ese dia no cuenta como pago del ultimo ano.
    for days in (365, 200, 100, 10):
        _add(db, days)
    out = _out(db)
    assert out.frequency_basis == "trailing_12m"
    assert out.frequency_per_year == 3


def test_frequency_is_insufficient_when_oldest_row_is_inside_the_cutoff(db):
    for days in (364, 200, 10):
        _add(db, days)
    out = _out(db)
    assert out.frequency_basis == "insufficient_coverage"
    assert out.frequency_per_year is None


# --- inciertos y ultima descarga ---------------------------------------------------

def test_uncertain_groups_are_listed_newest_first_with_sorted_amounts(db):
    for days, amounts in ((300, ("0.5", "0.2")), (100, ("0.9", "0.3"))):
        for amount in amounts:
            _add(db, days, amount, source="yahoo_finance")
    out = _out(db)
    assert out.count == 0 and out.records == []
    assert [(AS_OF - u.ex_date).days for u in out.uncertain] == [100, 300]
    assert [u.amounts for u in out.uncertain] == [[0.3, 0.9], [0.2, 0.5]]


def test_last_fetched_at_is_the_newest_and_ignores_missing(db):
    old = datetime(2026, 10, 1, 8, tzinfo=UTC)
    new = datetime(2026, 11, 20, 12, tzinfo=UTC)
    _add(db, 50, "1.0", fetched=old)
    _add(db, 40, "2.0", fetched=new)
    _add(db, 30, "3.0", fetched=None)
    out = _out(db)
    assert out.last_fetched_at is not None
    assert out.last_fetched_at.replace(tzinfo=UTC) == new


# --- aislamiento por tenant (predicado explicito, sin el listener global) ---------

def test_explicit_tenant_filter_isolates_dividends(db, explicit_scope_only):
    _add(db, 30, "1.0")
    _add(db, 20, "2.0", tenant_key="other_tenant_id")
    _add(db, 10, "3.0", tenant_key="other_tenant_id")
    out = _out(db)
    assert out.count == 1 and out.records[0].amount == 1.0


def test_records_are_listed_newest_first(db):
    for days in (400, 20, 200):
        _add(db, days, str(days))
    assert [(AS_OF - r.ex_date).days for r in _out(db).records] == [20, 200, 400]
