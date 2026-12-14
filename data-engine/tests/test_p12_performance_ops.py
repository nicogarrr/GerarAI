"""P12 rendimiento/ops: N+1 en lote, stampede de caché, salud y presupuestos.

Cada test fija el comportamiento (mismo resultado que la versión secuencial)
y, donde importa, el número de consultas/viajes: que vuelva el N+1 o el
stampede debe romper aquí, no en producción.
"""
from __future__ import annotations

import threading
import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.core import cache as cache_module
from app.core.cache import cached, reset_cache_stats
from app.core.latency_budgets import DEFAULT_BUDGET_MS, budget_for_route
from app.models.entities import (
    Base,
    MarketObservation,
    Portfolio,
    PortfolioDailySnapshot,
)
from app.services.market_snapshot_service import build_snapshot
from app.services.portfolio_snapshot_service import ranked_daily_snapshots
from app.services.provider_brake import open_brakes


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def _portfolio(db, name):
    portfolio = Portfolio(name=name, base_currency="EUR")
    db.add(portfolio)
    db.flush()
    return portfolio


def _snap(db, portfolio, day, total):
    snap = PortfolioDailySnapshot(
        portfolio_id=portfolio.id,
        snapshot_date=day,
        base_currency="EUR",
        positions_value_base=Decimal(total),
        cash_value_base=Decimal("0"),
        total_value_base=Decimal(total),
        net_external_flow_base=Decimal("0"),
        daily_return=None,
        pricing_coverage=Decimal("1"),
    )
    db.add(snap)
    db.flush()
    return snap


def test_ranked_daily_snapshots_one_query_latest_and_previous(db):
    today = date(2026, 12, 14)
    portfolios = [_portfolio(db, f"P{i}") for i in range(5)]
    for i, portfolio in enumerate(portfolios):
        _snap(db, portfolio, today - timedelta(days=2), str(100 + i))
        _snap(db, portfolio, today - timedelta(days=1), str(200 + i))
        _snap(db, portfolio, today, str(300 + i))
    db.commit()
    portfolio_ids = [p.id for p in portfolios]  # antes de contar: commit expira

    statements: list[str] = []

    @event.listens_for(db.get_bind(), "before_cursor_execute")
    def _count(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    ranked = ranked_daily_snapshots(db, portfolio_ids, max_rank=2)
    assert len(statements) == 1  # una consulta, no una por cartera
    for i, portfolio in enumerate(portfolios):
        rows = ranked[portfolio.id]
        assert [r.snapshot_date for r in rows] == [
            today,
            today - timedelta(days=1),
        ]
        assert rows[0].total_value_base == Decimal(300 + i)
        assert rows[1].total_value_base == Decimal(200 + i)


def test_ranked_daily_snapshots_before_and_empty(db):
    today = date(2026, 12, 14)
    portfolio = _portfolio(db, "A")
    _snap(db, portfolio, today - timedelta(days=3), "100")
    _snap(db, portfolio, today, "110")
    db.commit()
    previous = ranked_daily_snapshots(db, [portfolio.id], before=today)
    assert previous[portfolio.id][0].snapshot_date == today - timedelta(days=3)
    assert ranked_daily_snapshots(db, []) == {}
    assert ranked_daily_snapshots(db, [999999]) == {}


def _observation(db, key, day, value, fetched_at):
    row = MarketObservation(
        metric_key=key,
        geography="US",
        observation_date=day,
        value=Decimal(value),
        unit="porcentaje",
        source="FRED",
        source_url="https://fred.stlouisfed.org/",
        fetched_at=fetched_at,
        vintage=fetched_at.date().isoformat(),
        status="observed",
    )
    db.add(row)
    db.flush()
    return row


def test_build_snapshot_picks_latest_observation_per_series(db):
    as_of = date(2026, 12, 11)
    generated = datetime(2026, 12, 14, tzinfo=UTC)
    # Serie con revisión: mismo día, fetched_at posterior gana.
    _observation(db, "treasury_10y_us", as_of, "4.10", datetime(2026, 12, 12, tzinfo=UTC))
    _observation(db, "treasury_10y_us", as_of, "4.20", datetime(2026, 12, 13, tzinfo=UTC))
    _observation(db, "treasury_2y_us", as_of, "3.90", datetime(2026, 12, 12, tzinfo=UTC))
    # Futura respecto a generated_at: no debe entrar (sin mirar el futuro).
    _observation(db, "vix_us", as_of, "99", datetime(2026, 12, 20, tzinfo=UTC))
    db.commit()

    snapshot = build_snapshot(db, as_of, generated)
    metrics = snapshot.metrics
    assert metrics["treasury_10y_us"]["value"] == pytest.approx(4.20)
    assert metrics["yield_curve_10y_2y_us"]["value"] == pytest.approx(0.30)
    assert "vix_us" not in metrics


class _FakeRedis:
    def __init__(self):
        self.store: dict[str, str] = {}
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            return self.store.get(key)

    def set(self, key, value, ex=None):
        with self._lock:
            self.store[key] = value
        return True


def test_cached_singleflight_computes_once_under_concurrency(monkeypatch):
    fake = _FakeRedis()
    monkeypatch.setattr(cache_module, "_redis_client", lambda: fake)
    reset_cache_stats()
    calls = {"n": 0}
    calls_lock = threading.Lock()

    @cached(prefix="market_data:p12", ttl=60, category="market_data")
    def compute(x):
        with calls_lock:
            calls["n"] += 1
        time.sleep(0.05)  # ventana para que el resto llegue en miss
        return {"x": x}

    results: list[dict] = []
    threads = [
        threading.Thread(target=lambda: results.append(compute(7)))
        for _ in range(8)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert calls["n"] == 1  # sin stampede: un cálculo, siete hits
    assert results == [{"x": 7}] * 8
    assert cache_module._inflight == {}  # registro limpio, sin fuga


def test_cached_without_redis_does_not_serialize(monkeypatch):
    monkeypatch.setattr(cache_module, "_redis_client", lambda: None)
    calls = {"n": 0}

    @cached(prefix="market_data:p12", ttl=60, category="market_data")
    def compute(x):
        calls["n"] += 1
        return x

    assert compute(1) == 1
    assert compute(1) == 1
    assert calls["n"] == 2  # fail-open de siempre: sin Redis se recalcula


class _FakePipeline:
    def __init__(self, client):
        self.client = client
        self.ops: list[tuple[str, str]] = []

    def get(self, key):
        self.ops.append(("get", key))
        return self

    def ttl(self, key):
        self.ops.append(("ttl", key))
        return self

    def execute(self):
        self.client.pipeline_executes += 1
        return [
            self.client.store.get(key) if op == "get" else self.client.ttls.get(key, -2)
            for op, key in self.ops
        ]


class _FakeBrakeRedis:
    def __init__(self):
        self.store = {"gdelt:circuit:open": "1", "provider_brake:yahoo:open": "1"}
        self.ttls = {"gdelt:circuit:open": 120, "provider_brake:yahoo:open": 45}
        self.pipeline_executes = 0
        self.direct_gets = 0

    def pipeline(self, transaction=False):
        return _FakePipeline(self)

    def get(self, key):
        self.direct_gets += 1
        return self.store.get(key)

    def ttl(self, key):
        return self.ttls.get(key, -2)


def test_open_brakes_one_pipeline_round_trip():
    client = _FakeBrakeRedis()
    brakes = open_brakes(client)
    assert client.pipeline_executes == 1
    assert client.direct_gets == 0
    assert [(b["provider"], b["ttl_seconds"]) for b in brakes] == [
        ("gdelt", 120),
        ("yahoo", 45),
    ]


def test_latency_budget_segment_boundary_and_health():
    assert budget_for_route("GET /api/health") == 1_000
    assert budget_for_route("/api/health/data-sources") == 1_000
    assert budget_for_route("/api/data-sources") == 2_000
    assert budget_for_route("/api/watchlist") == 2_500
    assert budget_for_route("/api/portfolio/{portfolio_id}") == 2_500
    # Sin frontera de segmento, estas heredarían presupuesto ajeno.
    assert budget_for_route("/api/portfolios-x") == DEFAULT_BUDGET_MS
    assert budget_for_route("/api/chatbot") == DEFAULT_BUDGET_MS
    assert budget_for_route("/api/healthcheck") == DEFAULT_BUDGET_MS
