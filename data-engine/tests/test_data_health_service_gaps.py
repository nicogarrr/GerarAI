"""data_health_service: rutas con timeout (Postgres simulado), fallos por capa y cache."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.entities import (
    Base,
    Company,
    ConnectorState,
    ProPickCandidate,
    ProPickRun,
    Tenant,
)
from app.services import data_health_service as dh

NOW = datetime(2026, 9, 25, 12, tzinfo=UTC)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with sessionmaker(engine)() as session:
        session.add(Tenant(id=1, external_id="one"))
        session.add(Company(id=1, ticker="GRF", name="Grifols", exchange="BME", currency="EUR",
                            company_type="mature", valuation_model="dcf"))
        session.commit()
        session.info["tenant_id"] = 1
        yield session
    engine.dispose()


class _Executed:
    def __init__(self):
        self.calls = []

    def __call__(self, statement, params=None):
        self.calls.append((str(statement), params))


def test_apply_query_timeouts_sets_both_local_limits():
    class FakeDb:
        execute = _Executed()

    fake = FakeDb()
    dh._apply_query_timeouts(fake, 1500)
    sql, params = fake.execute.calls[0]
    assert "statement_timeout" in sql and "lock_timeout" in sql
    assert params == {"ms": "1500"}


def test_inventory_requires_tenant(db):
    db.info.pop("tenant_id")
    with pytest.raises(ValueError, match="Tenant"):
        dh.inventory(db)
    with pytest.raises(ValueError, match="Tenant"):
        dh.read_inventory(db)


def test_utc_helper_adds_zone_only_when_naive():
    assert dh.utc(None) is None
    naive = datetime(2026, 1, 1)
    assert dh.utc(naive).tzinfo is UTC
    aware = datetime(2026, 1, 1, tzinfo=UTC)
    assert dh.utc(aware) is aware


def test_timed_postgres_path_reapplies_limits_and_marks_stale_and_empty(db, monkeypatch):
    monkeypatch.setattr(db.get_bind().dialect, "name", "postgresql", raising=False)
    applied = []
    monkeypatch.setattr(dh, "_apply_query_timeouts", lambda _db, ms: applied.append(ms))
    old = NOW - timedelta(days=400)

    def groups(_db, *, table, **_kw):
        return [("sec", 1, old)] if table == "financial_facts" else []

    monkeypatch.setattr(dh, "_coverage_groups", groups)
    result = dh.inventory(db, now=NOW, statement_timeout_ms=2500)
    by_layer = {row["layer"]: row for row in result["sources"]}
    assert by_layer["Fundamentales"]["status"] == "stale"
    assert by_layer["Fundamentales"]["coverage_pct"] == 100.0
    assert by_layer["Documentos"]["status"] == "empty"
    assert set(applied) == {2500}
    assert len(applied) >= 6


def test_layer_failure_rolls_back_and_reapplies_limit(db, monkeypatch):
    monkeypatch.setattr(db.get_bind().dialect, "name", "postgresql", raising=False)
    applied = []
    monkeypatch.setattr(dh, "_apply_query_timeouts", lambda _db, ms: applied.append(ms))

    def boom(_db, **_kw):
        raise RuntimeError("canceling statement due to statement timeout")

    monkeypatch.setattr(dh, "_coverage_groups", boom)
    result = dh.inventory(db, now=NOW, statement_timeout_ms=100)
    assert [row["status"] for row in result["sources"]] == ["error"] * 4
    assert all(row["covered"] is None for row in result["sources"])
    assert len(applied) >= 9


def test_connector_read_failure_yields_error_row_and_no_connectors(db, monkeypatch):
    real = db.scalars

    def scalars(statement, *a, **kw):
        if "connector_states" in str(statement):
            raise RuntimeError("down")
        return real(statement, *a, **kw)

    monkeypatch.setattr(db, "scalars", scalars)
    applied = []
    monkeypatch.setattr(dh, "_apply_query_timeouts", lambda _db, ms: applied.append(ms))
    monkeypatch.setattr(db.get_bind().dialect, "name", "postgresql", raising=False)
    monkeypatch.setattr(dh, "_coverage_groups", lambda _db, **_kw: [])
    result = dh.inventory(db, now=NOW, statement_timeout_ms=50)
    errors = [row for row in result["sources"] if row["layer"] == "Conectores"]
    assert errors and errors[0]["status"] == "error"
    assert result["connectors"] == [] or all(c["source"].startswith("ProPicks") for c in result["connectors"])


def test_propick_read_failure_is_reported_as_error_connector(db, monkeypatch):
    real = db.scalar

    def scalar(statement, *a, **kw):
        if "propick_runs" in str(statement):
            raise RuntimeError("down")
        return real(statement, *a, **kw)

    monkeypatch.setattr(db, "scalar", scalar)
    applied = []
    monkeypatch.setattr(dh, "_apply_query_timeouts", lambda _db, ms: applied.append(ms))
    monkeypatch.setattr(db.get_bind().dialect, "name", "postgresql", raising=False)
    monkeypatch.setattr(dh, "_coverage_groups", lambda _db, **_kw: [])
    result = dh.inventory(db, now=NOW, statement_timeout_ms=50)
    propick = [c for c in result["connectors"] if c["source"].startswith("ProPicks")]
    assert propick == [{"source": "ProPicks · último run", "last_success": None,
                        "last_attempt": None, "status": "error", "errors": None}]


def test_propick_stale_run_is_reported_stale(db):
    run = ProPickRun(as_of=NOW - timedelta(days=30), status="completed", funnel_version="v1",
                     universe_size=1, tenant_id=1)
    db.add(run)
    db.flush()
    db.add(ProPickCandidate(run_id=run.id, company_id=1, tenant_id=1, passed=True, score=1.0))
    db.commit()
    result = dh.inventory(db, now=NOW)
    propick = [c for c in result["connectors"] if c["source"].startswith("ProPicks")][0]
    assert propick["status"] == "stale"
    assert propick["last_success"] is None


def test_rss_and_backfill_aggregates_with_degraded_and_empty(db):
    stamp = NOW - timedelta(hours=1)
    db.add_all([
        ConnectorState(tenant_id=1, connector=dh.RSS_FEED_CONNECTOR, feed_url="a", consecutive_errors=2,
                       last_started_at=stamp),
        ConnectorState(tenant_id=1, connector=dh.RSS_FEED_CONNECTOR, feed_url="b"),
        ConnectorState(tenant_id=1, connector=dh.SEC_BACKFILL_CONNECTOR, company_id=1,
                       metadata_={"status": "skipped"}),
        ConnectorState(tenant_id=1, connector=dh.SEC_BACKFILL_CONNECTOR, feed_url="x",
                       consecutive_errors=1, last_started_at=stamp),
        ConnectorState(tenant_id=1, connector=dh.SEC_BACKFILL_CONNECTOR, feed_url="y",
                       last_success_at=stamp),
        ConnectorState(tenant_id=1, connector=dh.SEC_BACKFILL_CONNECTOR, feed_url="z"),
    ])
    db.commit()
    result = dh.inventory(db, now=NOW)
    rss = [c for c in result["connectors"] if c["source"].startswith(dh.RSS_FEED_CONNECTOR)][0]
    assert rss["status"] == "degraded" and rss["errors"] == 1
    backfill = [c for c in result["connectors"] if c["source"].startswith(dh.SEC_BACKFILL_CONNECTOR)][0]
    assert "ok 1 · omitidas 2 · error 1" in backfill["source"]
    assert backfill["status"] == "degraded"


def test_read_inventory_caches_and_evicts_when_cache_is_large(db, monkeypatch):
    monkeypatch.setattr(dh, "_CACHE", {})
    calls = []
    monkeypatch.setattr(dh, "inventory", lambda _db: calls.append(1) or {"n": len(calls)})
    assert dh.read_inventory(db) == {"n": 1}
    assert dh.read_inventory(db) == {"n": 1}
    assert len(calls) == 1
    for key in range(200, 400):
        dh._CACHE[key] = (0.0, {})
    db.info["tenant_id"] = 2
    assert dh.read_inventory(db) == {"n": 2}
    assert list(dh._CACHE) == [2]


def test_read_inventory_single_flight_and_passes_timeout(db, monkeypatch):
    import threading

    monkeypatch.setattr(dh, "_CACHE", {})
    monkeypatch.setattr(dh, "_TENANT_LOCKS", {})
    seen_timeouts = []
    entered = threading.Event()
    release = threading.Event()

    def slow_inventory(_db, *, statement_timeout_ms=None):
        seen_timeouts.append(statement_timeout_ms)
        entered.set()
        release.wait(timeout=2)
        return {"ok": True}

    monkeypatch.setattr(dh, "inventory", slow_inventory)
    results = []

    def worker():
        results.append(dh.read_inventory(db))

    t1 = threading.Thread(target=worker)
    t1.start()
    assert entered.wait(timeout=2)
    t2 = threading.Thread(target=worker)
    t2.start()
    release.set()
    t1.join(timeout=2)
    t2.join(timeout=2)
    assert seen_timeouts == [dh._READ_STATEMENT_TIMEOUT_MS]
    assert results == [{"ok": True}, {"ok": True}]
