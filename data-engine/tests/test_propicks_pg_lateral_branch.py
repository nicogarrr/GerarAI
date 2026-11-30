"""Rama PostgreSQL (LATERAL) del ultimo precio en ProPicks, con un db falso.

El SQL ya se verifica contra PostgreSQL real; aqui se fuerza la rama
``dialect.name == "postgresql"`` sobre SQLite simulando solo la consulta
``text()``: mapeo por empresa, resultado vacio y ``setdefault`` ante filas
duplicadas. El resto de consultas va a la base real en memoria.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.sql.elements import TextClause

from app.api.routes import propicks as route
from app.core.database import Base
from app.models import Company, MarketPrice, ProPickCandidate, ProPickRun, Tenant
from app.services import propicks_unified_adapter as adapter

NOW = datetime(2026, 11, 15, 22, 0, tzinfo=UTC)


@pytest.fixture
def real():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session = sessionmaker(engine)()
    session.add(Tenant(id=1, external_id="a"))
    session.commit()
    session.info["tenant_id"] = 1
    yield session
    session.close()
    engine.dispose()


class PgDb:
    """Proxy: dice ser PostgreSQL y simula solo las consultas text()."""

    def __init__(self, real, text_rows):
        self._real, self._rows = real, text_rows
        self.text_calls = []

    def get_bind(self):
        return SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))

    def _fake(self, statement, params):
        self.text_calls.append((str(statement), params))
        rows = self._rows
        return SimpleNamespace(all=lambda: list(rows))

    def execute(self, statement, params=None, *a, **kw):
        if isinstance(statement, TextClause):
            return self._fake(statement, params)
        return self._real.execute(statement, params, *a, **kw)

    def scalars(self, statement, params=None, *a, **kw):
        if isinstance(statement, TextClause):
            return self._fake(statement, params)
        return self._real.scalars(statement, *a, **kw) if params is None else \
            self._real.scalars(statement, params, *a, **kw)

    def __getattr__(self, name):
        return getattr(self._real, name)


def _company(db, cid):
    db.add(Company(id=cid, ticker=f"T{cid}", name=f"Co {cid}", exchange="NYSE", currency="USD",
                   sector="x", industry="x", company_type="large_cap", valuation_model="dcf"))
    db.commit()


def _price(db, cid, day, close):
    db.add(MarketPrice(company_id=cid, date=day, open=close, high=close, low=close, close=close,
                       adj_close=close, volume=1, quote_currency="USD", source="t"))
    db.commit()


# --- propicks_unified_adapter._latest_prices -------------------------------

def test_adapter_postgres_branch_maps_ids_to_price_rows(real):
    _company(real, 1)
    _company(real, 2)
    _price(real, 1, date(2026, 11, 10), Decimal("10"))
    _price(real, 2, date(2026, 11, 12), Decimal("20"))
    ids = [r.id for r in real.query(MarketPrice).order_by(MarketPrice.company_id)]
    db = PgDb(real, ids)
    got = adapter._latest_prices(db, [1, 2])
    assert {k: float(v.close) for k, v in got.items()} == {1: 10.0, 2: 20.0}
    sql, params = db.text_calls[0]
    assert "LATERAL" in sql and params == {"ids": [1, 2]}


def test_adapter_postgres_branch_empty_result_returns_empty_dict(real):
    db = PgDb(real, [])
    assert adapter._latest_prices(db, [1, 2]) == {}
    assert len(db.text_calls) == 1


def test_adapter_postgres_branch_skips_when_no_company_ids(real):
    db = PgDb(real, [1])
    assert adapter._latest_prices(db, []) == {}
    assert db.text_calls == []


# --- routes.propicks.get_run ------------------------------------------------

def _seed_run(real, company_ids):
    run = ProPickRun(tenant_id=1, as_of=NOW, status="completed", funnel_version="v1", universe_size=5)
    real.add(run)
    real.flush()
    for cid in company_ids:
        _company(real, cid)
        real.add(ProPickCandidate(tenant_id=1, run_id=run.id, company_id=cid, passed=True,
                                  score=50.0 + cid, rank=cid))
    real.commit()
    return run.id


def _price_row(company_id, close, day):
    # Modelo real sin persistir: mismas columnas que devuelve el SELECT LATERAL.
    return MarketPrice(company_id=company_id, close=close, date=day)


def test_route_postgres_branch_maps_prices_and_keeps_first_row_per_company(real):
    run_id = _seed_run(real, [1, 2, 3])
    rows = [
        _price_row(1, Decimal("11.5"), date(2026, 11, 13)),
        _price_row(1, Decimal("999"), date(2026, 1, 1)),  # duplicado: setdefault conserva el primero
        _price_row(2, None, date(2026, 11, 12)),  # fecha sin cierre
    ]
    db = PgDb(real, rows)
    out = route.get_run(run_id, only_passed=True, db=db)
    by_id = {c.company_id: c for c in out.candidates}
    assert by_id[1].current_price == 11.5 and by_id[1].price_as_of == date(2026, 11, 13)
    assert by_id[2].current_price is None and by_id[2].price_as_of == date(2026, 11, 12)
    assert by_id[3].current_price is None and by_id[3].price_as_of is None
    sql, params = db.text_calls[0]
    assert "LATERAL" in sql and sorted(params["ids"]) == [1, 2, 3]


def test_route_postgres_branch_without_price_rows_is_honest_none(real):
    run_id = _seed_run(real, [1])
    out = route.get_run(run_id, only_passed=True, db=PgDb(real, []))
    assert out.candidates[0].current_price is None and out.candidates[0].price_as_of is None


def test_route_postgres_branch_not_queried_without_candidates(real):
    run_id = _seed_run(real, [])
    db = PgDb(real, [_price_row(1, Decimal("1"), date(2026, 1, 1))])
    out = route.get_run(run_id, only_passed=True, db=db)
    assert out.candidates == [] and db.text_calls == []
