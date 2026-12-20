"""load_unified: la BD devuelve solo lo que la vista usa (no historicos completos)."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from statistics import median
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models import CalculatedMetric, Company, MarketPrice, Tenant
from app.services import propicks_radar_quality as quality
from app.services import propicks_unified_adapter as adapter
from app.services.propicks_radar_store import FORMULA_VERSION, latest_public_signals, save_snapshot
from app.services.valuation_metrics_service import METRIC_PB, METRIC_VERSION

AS_OF = date(2026, 12, 2)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    s = sessionmaker(engine)()
    s.add(Tenant(id=1, external_id="a"))
    s.commit()
    s.info["tenant_id"] = 1
    return s


def _co(db, cid, currency="USD", ticker=None):
    db.add(Company(id=cid, ticker=ticker or f"T{cid}", name=f"C{cid}", exchange="NYSE",
                   currency=currency, sector="x", industry="x", company_type="large_cap",
                   valuation_model="dcf"))
    db.commit()


def _prices(db, cid, days, unit="USD", volume=1000, close=10.0, start=0):
    db.add_all([
        MarketPrice(company_id=cid, date=AS_OF - timedelta(days=start + d), open=close, high=close,
                    low=close, close=close + d, adj_close=close, volume=volume + d,
                    quote_currency=unit, source="t")
        for d in range(days)
    ])
    db.commit()


def _reference_liquidity(db, company_ids):
    """Semantica anterior: todo el historico en Python y recorte a 20."""
    companies = {c.id: c for c in db.query(Company).filter(Company.id.in_(company_ids))}
    rows = (db.query(MarketPrice)
            .filter(MarketPrice.company_id.in_(company_ids), MarketPrice.close.is_not(None),
                    MarketPrice.close > 0, MarketPrice.volume.is_not(None), MarketPrice.volume > 0)
            .order_by(MarketPrice.company_id, MarketPrice.date.desc(), MarketPrice.id.desc()).all())
    out: dict[int, list[float]] = {}
    for r in rows:
        unit = (r.quote_currency or "").strip().upper() or None
        if unit is None:
            c = companies.get(r.company_id)
            if c is None or not quality._legacy_unit_is_verified_usd(c.ticker, c.currency):
                continue
        elif unit != "USD":
            continue
        vals = out.setdefault(r.company_id, [])
        if len(vals) < quality.LIQUIDITY_SESSIONS:
            vals.append(float(r.close) * float(r.volume))
    return {cid: (median(v), len(v)) for cid, v in out.items()}


def test_liquidity_matches_full_history_semantics_and_reads_20_rows(db):
    _co(db, 1)                      # USD, historico largo
    _co(db, 2)                      # USD declarado, filas legacy sin unidad
    _co(db, 3, currency="")         # ficha vacia: legacy NO verificable
    _co(db, 4, ticker="Q.L", currency="GBP")  # sufijo no USD
    _co(db, 5)                      # sesiones recientes en GBX, antiguas en USD
    _prices(db, 1, 400)
    _prices(db, 2, 30, unit=None)
    _prices(db, 3, 30, unit=None)
    _prices(db, 4, 30, unit="")
    _prices(db, 5, 10, unit="GBX")
    _prices(db, 5, 40, unit=" usd ", start=10)
    _prices(db, 1, 5, volume=0, start=500)  # volumen 0: no cuenta
    ids = [1, 2, 3, 4, 5]
    assert quality._liquidity(db, ids) == _reference_liquidity(db, ids)
    assert quality._liquidity(db, ids)[1][1] == 20
    assert 3 not in quality._liquidity(db, ids) and 4 not in quality._liquidity(db, ids)
    # Solo 20 filas por empresa llegan a Python, no las 400.
    fetched = quality._liquidity_rows(db, [1], [1])
    assert len(fetched) == 20
    assert quality._liquidity(db, []) == {}


def test_liquidity_reads_prices_in_one_statement(db):
    _co(db, 1)
    _prices(db, 1, 120)
    expected = _reference_liquidity(db, [1])
    statements = []

    def capture(conn, cursor, statement, params, context, many):
        if "market_prices" in statement.lower():
            statements.append(statement)

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", capture)
    try:
        assert quality._liquidity(db, [1]) == expected
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert len(statements) == 1


def test_discarded_sessions_do_not_consume_the_20_slots(db):
    _co(db, 1)
    _prices(db, 1, 15, unit="EUR")            # las 15 mas recientes no son USD
    _prices(db, 1, 30, unit="USD", start=15)
    result = quality._liquidity(db, [1])
    assert result == _reference_liquidity(db, [1])
    assert result[1][1] == 20


class _FakeBind:
    dialect = SimpleNamespace(name="postgresql")


def test_postgres_branch_projects_lateral_rows(monkeypatch):
    calls = []

    class Result:
        def all(self):
            return [(1, AS_OF, 42, 100, "USD")]

    class FakeDb:
        def get_bind(self):
            return _FakeBind()

        @contextmanager
        def begin_nested(self):
            yield

        def execute(self, stmt, params):
            assert "SELECT v.cid, m.date, m.close, m.volume, m.quote_currency" in str(stmt)
            calls.append(params)
            return Result()

    rows = quality._liquidity_rows(FakeDb(), [1, 2], [1])
    assert rows == [(1, AS_OF, 42, 100, "USD")]
    assert calls == [{"ids": [1, 2], "verified": [1], "sessions": quality.LIQUIDITY_SESSIONS}]


def test_postgres_branch_falls_back_when_lateral_fails(db, monkeypatch):
    _co(db, 1)
    _prices(db, 1, 30)
    real = db.get_bind
    state = {"first": True}

    def get_bind(*a, **kw):
        if state.pop("first", False):
            return _FakeBind()
        return real(*a, **kw)

    monkeypatch.setattr(db, "get_bind", get_bind)
    # En SQLite el texto con unnest/LATERAL falla: cae a la ruta generica.
    assert len(quality._liquidity_rows(db, [1], [1])) == 20


def test_latest_pb_returns_only_latest_period_per_company(db):
    for cid in (1, 2):
        _co(db, cid)
        for d in range(60):
            db.add(CalculatedMetric(
                tenant_id=1, company_id=cid, metric=METRIC_PB, value=float(d), period=(AS_OF - timedelta(days=d)).isoformat(),
                formula="t", definition_version=METRIC_VERSION, status="ok", unit="decimal", fiscal_year=2026))
    db.commit()
    got = adapter._latest_pb(db, [1, 2])
    assert {k: v.period for k, v in got.items()} == {1: AS_OF.isoformat(), 2: AS_OF.isoformat()}
    assert got[1].value == 0.0
    assert adapter._latest_pb(db, []) == {}


def test_dca_signals_can_be_scoped_to_company_ids(db):
    for cid in (1, 2, 3):
        _co(db, cid)
        save_snapshot(db, cid, {"status": "ok", "formula_version": FORMULA_VERSION}, now=datetime(2026, 12, 2, 10, tzinfo=UTC))
    scoped = latest_public_signals(db, as_of=AS_OF, company_ids=[3])
    assert [s["company_id"] for s in scoped] == [3]
    # Sin alcance, el limite de 1 deja fuera a las empresas con id mayor.
    unscoped = latest_public_signals(db, as_of=AS_OF, company_limit=1)
    assert [s["company_id"] for s in unscoped] == [1]
    assert [s["company_id"] for s in adapter._dca_inputs(db, {2}, AS_OF).values()] == [2]


def test_funnel_passed_without_run_is_empty(db):
    assert quality._funnel_passed(db, None) == set()


def test_fcf_pairs_skip_quarterly_and_single_year_facts(db):
    from app.models import FinancialFact

    _co(db, 1)
    _co(db, 2)

    def fact(cid, year, quarter=None, value=1.0, unit="USD"):
        db.add(FinancialFact(
            tenant_id=1, company_id=cid, metric=quality.FCF_METRIC, value=value, unit=unit,
            period=f"FY{year}" if quarter is None else f"Q{quarter}-{year}", fiscal_year=year,
            fiscal_quarter=None if quarter is None else f"Q{quarter}", filed=date(year + 1, 2, 1)))

    fact(1, 2025)
    fact(1, 2024, value=2.0)
    fact(1, 2025, quarter=3, value=99.0)   # trimestre: no es un FY
    fact(2, 2025)                          # un solo ejercicio: sin par
    db.commit()
    pairs = quality._fcf_pairs(db, [1, 2])
    assert pairs == {1: (1.0, 2.0, True)}


@pytest.mark.parametrize("ticker,currency,expected", [
    ("AAA", "GBX", False),      # subunidad declarada
    ("AAA", "USD", True),
    ("AAA", "", False),
    ("BP.L", "USD", False),     # sufijo con unidad conocida no USD
    ("AAA", "EUR", False),
])
def test_legacy_unit_verified_usd_rules(ticker, currency, expected):
    assert quality._legacy_unit_is_verified_usd(ticker, currency) is expected


def test_quality_for_unknown_company_is_skipped(db):
    assert quality.quality_for_companies(db, [999], as_of=AS_OF) == {}


def test_empty_company_lists_short_circuit(db):
    assert quality._latest_metric_values(db, [], "market_cap") == {}
    assert quality._fcf_pairs(db, []) == {}
    assert quality._fundamentals_age_days(db, [], as_of=AS_OF) == {}
    assert quality.quality_for_companies(db, [], as_of=AS_OF) == {}


def test_dca_inputs_scopes_the_snapshot_read_to_the_run_companies(db, monkeypatch):
    """Mutante M-F: sin company_ids se leen 2 payloads x 1000 empresas y las de id alto se pierden."""
    seen = {}

    def spy(db_, **kwargs):
        seen.update(kwargs)
        return [{"company_id": 5, "payload": {}}, {"company_id": 9, "payload": {}}]

    monkeypatch.setattr(adapter, "latest_public_signals", spy)
    out = adapter._dca_inputs(db, {5, 6}, AS_OF)
    assert seen["as_of"] == AS_OF
    assert set(seen["company_ids"]) == {5, 6}
    assert list(out) == [5]


def test_liquidity_lateral_keeps_plain_date_order():
    # #6675 (ORDER BY company_id DESC, date DESC) fue un no-op medido en prod; se mantiene el orden simple.
    sql = " ".join(quality._LIQUIDITY_LATERAL_PG.split())
    assert "ORDER BY date DESC LIMIT :sessions" in sql
    assert "company_id DESC" not in sql


def test_latest_pb_lateral_sql_shape_and_tenant_scope(db):
    from sqlalchemy.dialects import postgresql

    captured = {}

    class Result:
        def all(self):
            return []

    class FakeDb:
        info = {"tenant_id": 7}

        def scalars(self, stmt):
            captured["sql"] = str(stmt.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": False}))
            captured["params"] = stmt.compile(dialect=postgresql.dialect()).params
            return Result()

    assert adapter._latest_pb_lateral(FakeDb(), [1, 2]) == {}
    sql = " ".join(captured["sql"].split())
    assert "JOIN LATERAL" in sql and "ORDER BY calculated_metrics.period DESC LIMIT" in sql
    assert "calculated_metrics.tenant_id =" in sql
    assert "calculated_metrics.id DESC" not in sql      # con tenant no hay desempate por id
    params = captured["params"]
    assert 7 in params.values()
    assert "price_to_book" in params.values() and "valuation-v1" in params.values()
    assert "calculated_metrics.metric =" in sql and "calculated_metrics.definition_version =" in sql
    import re

    limit_name = re.search(r"LIMIT %\((\w+)\)s", captured["sql"]).group(1)
    assert params[limit_name] == 1


def test_latest_pb_lateral_without_tenant_keeps_id_tiebreak():
    from sqlalchemy.dialects import postgresql

    seen = {}

    class Result:
        def all(self):
            return []

    class FakeDb:
        info = {}

        def scalars(self, stmt):
            seen["sql"] = " ".join(str(stmt.compile(dialect=postgresql.dialect())).split())
            return Result()

    adapter._latest_pb_lateral(FakeDb(), [1])
    assert "calculated_metrics.period DESC, calculated_metrics.id DESC" in seen["sql"]


def test_latest_pb_lateral_returns_rows_by_company():
    # nosemgrep: gerarai-orm-fake-simplenamespace -- filas de resultado de una consulta SQL falsa; company_id es solo el valor devuelto, sin scoping que probar
    rows = [SimpleNamespace(company_id=1, id=10), SimpleNamespace(company_id=2, id=20)]
    calls = []

    class Result:
        def __init__(self, data):
            self.data = data

        def all(self):
            return self.data

    class FakeDb:
        info = {"tenant_id": 1}

        def scalars(self, stmt):
            calls.append(stmt)
            return Result([10, 20] if len(calls) == 1 else rows)

    got = adapter._latest_pb_lateral(FakeDb(), [1, 2])
    assert set(got) == {1, 2}
    from sqlalchemy.dialects import postgresql

    final = calls[1].compile(dialect=postgresql.dialect())
    final_sql = " ".join(str(final).split())
    assert "calculated_metrics.id IN" in final_sql
    assert "calculated_metrics.tenant_id =" in final_sql      # la lectura final por id tambien va acotada al tenant
    assert 1 in final.params.values()


def _first_call_pg(db, monkeypatch):
    real = db.get_bind
    state = {"first": True}

    def get_bind(*a, **kw):
        if state.pop("first", False):
            return _FakeBind()
        return real(*a, **kw)

    monkeypatch.setattr(db, "get_bind", get_bind)


def test_latest_pb_postgres_branch_falls_back_to_window(db, monkeypatch):
    for cid in (1, 2):
        _co(db, cid)
        for d in range(5):
            db.add(CalculatedMetric(
                tenant_id=1, company_id=cid, metric=METRIC_PB, value=float(d), period=(AS_OF - timedelta(days=d)).isoformat(),
                formula="t", definition_version=METRIC_VERSION, status="ok", unit="decimal", fiscal_year=2026))
    db.commit()
    _first_call_pg(db, monkeypatch)
    # SQLite no entiende LATERAL/unnest: cae a la ventana generica con el mismo resultado.
    got = adapter._latest_pb(db, [1, 2])
    assert {k: v.value for k, v in got.items()} == {1: 0.0, 2: 0.0}


def test_latest_pb_postgres_branch_returns_lateral_result(db, monkeypatch):
    _first_call_pg(db, monkeypatch)
    monkeypatch.setattr(adapter, "_latest_pb_lateral", lambda d, ids: {99: "x"})
    assert adapter._latest_pb(db, [1]) == {99: "x"}


def test_latest_prices_postgres_branch(monkeypatch):
    seen = []

    class Result:
        def __init__(self, data):
            self.data = data

        def all(self):
            return self.data

    # nosemgrep: gerarai-orm-fake-simplenamespace -- filas de resultado de una consulta SQL falsa; company_id es solo el valor devuelto, sin scoping que probar
    rows = [SimpleNamespace(company_id=1, id=5)]

    class FakeDb:
        def get_bind(self):
            return _FakeBind()

        def scalars(self, stmt, params=None):
            seen.append(params)
            return Result([5] if params else rows)

    assert adapter._latest_prices(FakeDb(), [1]) == {1: rows[0]}

    class EmptyDb(FakeDb):
        def scalars(self, stmt, params=None):
            return Result([])

    assert adapter._latest_prices(EmptyDb(), [1]) == {}
