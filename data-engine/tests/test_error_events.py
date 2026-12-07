"""error_events: tabla, upsert por firma, hook de report_exception y fallos finales de jobs (sin red)."""

from __future__ import annotations

import importlib.util
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core import error_events as ee
from app.core import error_reporting as er
from app.models.entities import Base, ErrorEvent
from app.workers import error_events_middleware as mw

VERSIONS = Path(__file__).parents[1] / "alembic/versions"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, VERSIONS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def factory():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


def _rec(factory, **over):
    kw = dict(
        component="back",
        error_type="RuntimeError",
        message="boom",
        traceback_text="tb",
        fingerprint=["RuntimeError", "app/x.py", "10"],
        route="/api/x",
        session_factory=factory,
    )
    kw.update(over)
    return ee.record_error_event(**kw)


def _rows(factory):
    with factory() as db:
        return list(db.scalars(select(ErrorEvent).order_by(ErrorEvent.id)))


# --- migracion --------------------------------------------------------------


def test_migration_chain_and_up_down_on_sqlite():
    migration = _load("0156_error_events")
    assert migration.down_revision == "0155_facts_tenant_co_upd_idx"
    assert migration.revision == "0156_error_events"
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        ops = Operations(MigrationContext.configure(conn))
        migration.op = ops  # el modulo usa alembic.op
        migration.upgrade()
        insp = sa.inspect(conn)
        cols = {c["name"]: c for c in insp.get_columns("error_events")}
        assert set(cols) == {
            "id",
            "signature",
            "component",
            "route",
            "error_type",
            "message",
            "traceback",
            "first_seen",
            "last_seen",
            "count",
            "status",
            "pr_url",
            "created_at",
            "updated_at",
        }
        assert {u["name"] for u in insp.get_unique_constraints("error_events")} == {
            "uq_error_events_signature"
        }
        assert {i["name"] for i in insp.get_indexes("error_events")} == {"ix_error_events_status_last_seen"}
        conn.execute(
            sa.text("insert into error_events (signature, component, error_type) values ('s','back','E')")
        )
        assert conn.execute(sa.text("select count, status from error_events")).one() == (1, "nuevo")
        with pytest.raises(sa.exc.IntegrityError):
            conn.execute(
                sa.text(
                    "insert into error_events (signature, component, error_type) values ('s2','mobile','E')"
                )
            )
    with engine.begin() as conn:
        migration.op = Operations(MigrationContext.configure(conn))
        migration.downgrade()
        assert "error_events" not in sa.inspect(conn).get_table_names()


def test_migration_matches_model():
    first, second = _load("0156_error_events"), _load("0157_error_events_front_meta")
    third = _load("0158_error_watcher")
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        ops = Operations(MigrationContext.configure(conn))
        for migration in (first, second):
            migration.op = ops
            migration.upgrade()
        mig_cols_before = {c["name"] for c in sa.inspect(conn).get_columns("error_events")}
        assert not {"resolved_at", "last_notified_at"} & mig_cols_before
        third.op = ops
        third.upgrade()
        mig_cols = {c["name"]: c["nullable"] for c in sa.inspect(conn).get_columns("error_events")}
        assert second.down_revision == "0156_error_events"
        third.downgrade()
        second.downgrade()
        after = {c["name"] for c in sa.inspect(conn).get_columns("error_events")}
        assert not {"build", "ua_class", "digest"} & after
    model_cols = {c.name: c.nullable for c in ErrorEvent.__table__.columns}
    assert mig_cols == model_cols


def test_single_alembic_head():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    root = Path(__file__).parents[1]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "alembic"))
    heads = ScriptDirectory.from_config(config).get_heads()
    # El head se deriva de la carpeta de migraciones (la de numero mas alto),
    # no se pinea: cada migracion nueva rompia este test sin que hubiera una
    # segunda cabeza real.
    latest = sorted((root / "alembic" / "versions").glob("[0-9][0-9][0-9][0-9]_*.py"))[-1].stem
    assert heads == [latest]


# --- upsert -------------------------------------------------------------------


def test_first_and_repeated_occurrence_share_one_row_with_counter(factory):
    t0 = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
    assert _rec(factory, now=t0, message="first", traceback_text="tb1")
    assert _rec(factory, now=t0 + timedelta(minutes=5), message="second", traceback_text="tb2")
    (row,) = _rows(factory)
    assert row.count == 2 and row.status == "nuevo" and row.component == "back" and row.route == "/api/x"
    assert row.first_seen.replace(tzinfo=UTC) == t0
    assert row.last_seen.replace(tzinfo=UTC) == t0 + timedelta(minutes=5)
    assert (row.message, row.traceback) == ("second", "tb2")  # la ultima ocurrencia manda


def test_different_signature_or_component_is_a_different_row(factory):
    assert _rec(factory)
    assert _rec(factory, fingerprint=["RuntimeError", "app/x.py", "11"])
    assert _rec(factory, component="worker")
    assert _rec(factory, error_type="ValueError")
    assert [r.count for r in _rows(factory)] == [1, 1, 1, 1]


def test_status_reopens_only_when_resolved_and_keeps_pr_url(factory):
    assert _rec(factory)
    with factory() as db:
        row = db.scalar(select(ErrorEvent))
        row.status, row.pr_url = "en_curso", "https://github.com/o/r/pull/1"
        db.commit()
    assert _rec(factory)
    (row,) = _rows(factory)
    assert (row.status, row.count, row.pr_url) == ("en_curso", 2, "https://github.com/o/r/pull/1")
    with factory() as db:
        db.scalar(select(ErrorEvent)).status = "resuelto"
        db.commit()
    assert _rec(factory)
    (row,) = _rows(factory)
    assert (row.status, row.count, row.pr_url) == ("reabierto", 3, "https://github.com/o/r/pull/1")


def test_message_and_traceback_are_redacted_and_bounded(factory):
    secret = "https://api.example.com/x?apikey=SECRETO123"
    assert _rec(
        factory,
        message=f"fallo {secret} " + "m" * 900,
        traceback_text="t" * 20000 + f"\nFile {secret}\n" + "t" * 100,
        route="/r" * 400,
    )
    (row,) = _rows(factory)
    assert "SECRETO123" not in row.message and "SECRETO123" not in row.traceback
    assert len(row.message) <= ee.MAX_MESSAGE and len(row.traceback) <= ee.MAX_TRACEBACK
    assert len(row.route) == ee.MAX_ROUTE
    assert row.traceback.endswith("t" * 100)  # se conserva el final (la causa)


def test_traceback_keeps_the_tail_and_message_keeps_the_head(factory):
    assert _rec(
        factory,
        message="CABEZA" + "m" * 900 + "COLA",
        traceback_text="CABEZA" + "t" * 20000 + "COLA",
    )
    (row,) = _rows(factory)
    assert row.traceback.endswith("COLA") and "CABEZA" not in row.traceback
    assert len(row.traceback) == ee.MAX_TRACEBACK
    assert row.message.startswith("CABEZA") and "COLA" not in row.message
    assert len(row.message) == ee.MAX_MESSAGE


def test_invalid_component_and_missing_route(factory):
    assert _rec(factory, component="mobile") is False
    assert _rows(factory) == []
    assert _rec(factory, route=None) and _rec(factory, fingerprint=["a"], route="")
    assert [r.route for r in _rows(factory)] == [None, None]


def test_write_failure_is_swallowed():
    def broken():
        raise RuntimeError("db down")

    assert (
        ee.record_error_event(
            component="back",
            error_type="E",
            message="m",
            traceback_text="t",
            fingerprint=["x"],
            session_factory=broken,
        )
        is False
    )


def test_concurrent_insert_race_falls_back_to_update(factory, monkeypatch):
    assert _rec(factory)
    real = ee._bump
    calls = {"n": 0}

    def flaky(db, model, signature, values, when):
        calls["n"] += 1
        return 0 if calls["n"] == 1 else real(db, model, signature, values, when)

    monkeypatch.setattr(ee, "_bump", flaky)
    assert _rec(factory)  # el primer UPDATE "no ve" la fila: INSERT choca y se reintenta el UPDATE
    (row,) = _rows(factory)
    assert row.count == 2 and calls["n"] == 2


def test_background_runs_recorder_and_releases_slot():
    done = threading.Event()
    seen = {}

    def fake(**kw):
        seen.update(kw)
        done.set()

    original = ee.record_error_event
    ee.record_error_event = fake
    try:
        assert ee.record_in_background(component="back", x=1)
        assert done.wait(5)
    finally:
        ee.record_error_event = original
    assert seen == {"component": "back", "x": 1}
    for _ in range(ee.MAX_INFLIGHT):
        assert ee._inflight.acquire(blocking=False)  # todos los huecos libres otra vez
    for _ in range(ee.MAX_INFLIGHT):
        ee._inflight.release()


def test_background_drops_when_saturated():
    for _ in range(ee.MAX_INFLIGHT):
        assert ee._inflight.acquire(blocking=False)
    before = ee.dropped
    try:
        assert ee.record_in_background(component="back") is False
        assert ee.dropped == before + 1
    finally:
        for _ in range(ee.MAX_INFLIGHT):
            ee._inflight.release()


def test_background_thread_start_failure_releases_slot(monkeypatch):
    class Boom:
        def __init__(self, *a, **k):
            pass

        def start(self):
            raise RuntimeError("no threads")

    monkeypatch.setattr(ee.threading, "Thread", Boom)
    assert ee.record_in_background(component="back") is False
    for _ in range(ee.MAX_INFLIGHT):
        assert ee._inflight.acquire(blocking=False)  # el hueco se devolvio
    for _ in range(ee.MAX_INFLIGHT):
        ee._inflight.release()


# --- hook de report_exception ---------------------------------------------------


def _exc():
    try:
        raise RuntimeError("fallo con https://api.example.com/x?apikey=SECRETO123")
    except RuntimeError as exc:
        return exc


def _reset():
    er._recent.clear()
    er._window_start = 0.0
    er._window_count = 0


def test_report_exception_persists_without_dsn_and_returns_false():
    _reset()
    calls = []
    settings = SimpleNamespace(error_tracking_dsn=None, error_events_enabled=True)
    assert (
        er.report_exception(
            _exc(),
            ref="r1",
            method="GET",
            path="/api/x",
            settings=settings,
            recorder=lambda **kw: calls.append(kw),
        )
        is False
    )
    (kw,) = calls
    assert kw["component"] == "back" and kw["route"] == "/api/x" and kw["error_type"] == "RuntimeError"
    assert "SECRETO123" not in kw["message"] and "SECRETO123" not in kw["traceback_text"]
    assert kw["fingerprint"][0] == "RuntimeError"


def test_report_exception_keeps_dsn_send_and_also_persists():
    _reset()
    calls, sent = [], threading.Event()
    settings = SimpleNamespace(
        error_tracking_dsn="https://abc@glitchtip.example.com/7", error_events_enabled=True
    )
    assert (
        er.report_exception(
            _exc(),
            ref="r",
            path="/p",
            settings=settings,
            sender=sent.set,
            recorder=lambda **kw: calls.append(kw),
        )
        is True
    )
    assert sent.wait(5) and len(calls) == 1


def test_dsn_per_minute_dedup_does_not_hide_occurrences_from_the_table():
    _reset()
    calls = []
    settings = SimpleNamespace(
        error_tracking_dsn="https://abc@glitchtip.example.com/7", error_events_enabled=True
    )
    exc = _exc()
    first = er.report_exception(
        exc, ref="r", settings=settings, sender=lambda: None, recorder=lambda **kw: calls.append(kw)
    )
    second = er.report_exception(
        exc, ref="r", settings=settings, sender=lambda: None, recorder=lambda **kw: calls.append(kw)
    )
    assert (first, second) == (True, False) and len(calls) == 2


def test_store_disabled_keeps_previous_behaviour():
    _reset()
    calls = []
    settings = SimpleNamespace(error_tracking_dsn=None)  # sin error_events_enabled
    assert (
        er.report_exception(_exc(), ref="r", settings=settings, recorder=lambda **kw: calls.append(kw))
        is False
    )
    assert calls == []
    off = SimpleNamespace(error_tracking_dsn=None, error_events_enabled=False)
    assert er.report_exception(_exc(), ref="r", settings=off, recorder=lambda **kw: calls.append(kw)) is False
    assert calls == []


def test_recorder_failure_never_breaks_report_exception():
    _reset()

    def boom(**kw):
        raise RuntimeError("recorder down")

    settings = SimpleNamespace(
        error_tracking_dsn="https://abc@glitchtip.example.com/7", error_events_enabled=True
    )
    assert er.report_exception(_exc(), ref="r", settings=settings, sender=lambda: None, recorder=boom) is True


def test_component_is_passed_through():
    _reset()
    calls = []
    settings = SimpleNamespace(error_tracking_dsn=None, error_events_enabled=True)
    er.report_exception(
        _exc(), ref="r", settings=settings, component="worker", recorder=lambda **kw: calls.append(kw)
    )
    assert calls[0]["component"] == "worker"


def test_default_recorder_writes_to_the_table(factory, monkeypatch):
    _reset()
    monkeypatch.setattr(
        ee, "record_in_background", lambda **kw: ee.record_error_event(session_factory=factory, **kw)
    )
    settings = SimpleNamespace(error_tracking_dsn=None, error_events_enabled=True)
    er.report_exception(_exc(), ref="r", path="/api/y", settings=settings)
    (row,) = _rows(factory)
    assert (row.component, row.route, row.error_type, row.count) == ("back", "/api/y", "RuntimeError", 1)


# --- fallos finales de jobs dramatiq -----------------------------------------------


class _Broker:
    def __init__(self, **options):
        self.actor = SimpleNamespace(options=options)

    def get_actor(self, name):
        return self.actor


def _msg(**options):
    return SimpleNamespace(actor_name="mi_actor", options=options)


@pytest.mark.parametrize(
    ("actor_opts", "msg_opts", "exc", "final"),
    [
        ({"max_retries": 3}, {"retries": 3}, RuntimeError("x"), True),
        ({"max_retries": 3}, {"retries": 2}, RuntimeError("x"), False),
        ({"max_retries": 3}, {"retries": 4}, RuntimeError("x"), True),
        ({"max_retries": 3}, {"max_retries": 1, "retries": 1}, RuntimeError("x"), True),
        ({"max_retries": 0}, {}, RuntimeError("x"), True),
        ({}, {"retries": 19}, RuntimeError("x"), False),
        ({}, {"retries": 20}, RuntimeError("x"), True),
        ({"max_retries": 3, "throws": ValueError}, {"retries": 3}, ValueError("x"), False),
        ({"max_retries": 3}, {"retries": 3}, None, False),
        ({"retry_when": lambda r, e: r < 2}, {"retries": 2}, RuntimeError("x"), True),
        ({"retry_when": lambda r, e: r < 2}, {"retries": 1}, RuntimeError("x"), False),
    ],
)
def test_is_final_failure(actor_opts, msg_opts, exc, final):
    assert mw.is_final_failure(_Broker(**actor_opts), _msg(**msg_opts), exc) is final


def test_middleware_reports_only_final_failures_as_worker(monkeypatch):
    calls = []
    monkeypatch.setattr(er, "report_exception", lambda exc, **kw: calls.append((exc, kw)))
    middleware = mw.ErrorEventsMiddleware()
    broker = _Broker(max_retries=2)
    middleware.after_process_message(broker, _msg(retries=0), exception=RuntimeError("a"))
    middleware.after_process_message(broker, _msg(retries=1), result=1)
    assert calls == []
    boom = RuntimeError("final")
    middleware.after_process_message(broker, _msg(retries=2), exception=boom)
    assert len(calls) == 1 and calls[0][0] is boom
    assert calls[0][1]["component"] == "worker" and calls[0][1]["path"] == "actor:mi_actor"


def test_middleware_swallows_its_own_failures(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("reporter down")

    monkeypatch.setattr(er, "report_exception", boom)
    mw.ErrorEventsMiddleware().after_process_message(
        _Broker(max_retries=0), _msg(), exception=RuntimeError("x")
    )
    mw.ErrorEventsMiddleware().after_process_message(object(), _msg(), exception=RuntimeError("x"))


def test_middleware_is_registered_after_retries_in_the_broker():
    from app.workers import dramatiq_app

    kinds = [type(m).__name__ for m in dramatiq_app.broker.middleware]
    assert "Retries" in kinds and "ErrorEventsMiddleware" in kinds
    assert kinds.index("ErrorEventsMiddleware") > kinds.index("Retries")


def test_permanent_actor_error_is_reported_and_transient_is_not(monkeypatch):
    from app.workers import dramatiq_app

    calls = []
    monkeypatch.setattr(er, "report_exception", lambda exc, **kw: calls.append((exc, kw)))
    permanent = ValueError("datos invalidos")
    out = dramatiq_app._handle_actor_error("act", permanent, ticker="X")
    assert out["status"] == "error" and calls[0][0] is permanent
    assert calls[0][1]["component"] == "worker" and calls[0][1]["ref"] == "actor:act"
    calls.clear()
    monkeypatch.setattr(dramatiq_app, "_is_transient", lambda exc: True)
    with pytest.raises(TimeoutError):
        dramatiq_app._handle_actor_error("act", TimeoutError("t"))
    assert calls == []


def test_report_permanent_swallows_reporter_errors(monkeypatch):
    from app.workers import dramatiq_app

    def boom(*a, **k):
        raise RuntimeError("down")

    monkeypatch.setattr(er, "report_exception", boom)
    dramatiq_app._report_permanent("act", ValueError("x"))
