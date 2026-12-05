"""Retencion de error_events: reglas, simulacro, lotes, tope y job (sin red)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models.entities import Base, ErrorEvent, ErrorEventBucket
from app.services import error_events_retention as er

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


@pytest.fixture
def factory():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


def cfg(**over):
    base = dict(error_events_retention_enabled=True, error_events_retention_dry_run=False)
    base.update(over)
    return SimpleNamespace(**base)


def ago(**kw):
    return NOW - timedelta(**kw)


def add(factory, sig, status="nuevo", last=None, resolved=None):
    with factory() as db:
        db.add(
            ErrorEvent(
                signature=sig,
                component="back",
                error_type="E",
                status=status,
                first_seen=last or ago(days=1),
                last_seen=last or ago(days=1),
                resolved_at=resolved,
            )
        )
        db.commit()


def sigs(factory):
    with factory() as db:
        return sorted(db.scalars(select(ErrorEvent.signature)))


def run(factory, settings=None, now=NOW):
    with factory() as db:
        return er.run_retention(db, now=now, settings=settings or cfg())


def test_disabled_does_nothing(factory):
    add(factory, "old", "resuelto", resolved=ago(days=99))
    assert run(factory, cfg(error_events_retention_enabled=False)) == {"status": "disabled"}
    assert sigs(factory) == ["old"]


def test_flags_are_off_and_dry_run_on_by_default():
    from app.core.config import Settings

    assert Settings.model_fields["error_events_retention_enabled"].default is False
    assert Settings.model_fields["error_events_retention_dry_run"].default is True


def test_resolved_rows_older_than_30_days_are_deleted_edge(factory):
    add(factory, "old", "resuelto", resolved=ago(days=30, seconds=1))
    add(factory, "edge", "resuelto", resolved=ago(days=30))
    add(factory, "recent", "resuelto", resolved=ago(days=29))
    result = run(factory)
    assert result["resolved"] == 1 and sigs(factory) == ["edge", "recent"]


def test_resolved_without_resolved_at_uses_last_seen(factory):
    add(factory, "old", "resuelto", last=ago(days=31))
    add(factory, "new", "resuelto", last=ago(days=2))
    run(factory)
    assert sigs(factory) == ["new"]


def test_resolved_at_wins_over_an_old_last_seen(factory):
    add(factory, "keep", "resuelto", last=ago(days=90), resolved=ago(days=1))
    run(factory)
    assert sigs(factory) == ["keep"]


@pytest.mark.parametrize("status", ["nuevo", "en_curso", "reabierto", "ignorado"])
def test_only_resolved_rows_are_removed_by_age(factory, status):
    add(factory, "x", status, last=ago(days=400), resolved=ago(days=400))
    run(factory)
    assert sigs(factory) == ["x"]


def test_dry_run_counts_but_deletes_nothing(factory):
    add(factory, "old", "resuelto", resolved=ago(days=99))
    with factory() as db:
        db.add(ErrorEventBucket(signature="old", bucket_start=ago(hours=49), count=1))
        db.commit()
    result = run(factory, cfg(error_events_retention_dry_run=True))
    assert result == {"status": "dry_run", "buckets": 1, "resolved": 1, "capped": 0}
    assert sigs(factory) == ["old"]
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(ErrorEventBucket)) == 1


def test_buckets_older_than_48_hours_are_deleted_edge(factory):
    with factory() as db:
        db.add_all(
            [
                ErrorEventBucket(signature="a", bucket_start=ago(hours=48, minutes=1), count=1),
                ErrorEventBucket(signature="a", bucket_start=ago(hours=48), count=1),
                ErrorEventBucket(signature="a", bucket_start=ago(hours=1), count=1),
            ]
        )
        db.commit()
    result = run(factory)
    assert result["buckets"] == 1
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(ErrorEventBucket)) == 2


def test_bucket_purge_without_rows_is_quiet(factory):
    assert run(factory) == {"status": "ok", "buckets": 0, "resolved": 0, "capped": 0}


def _fill(factory, n, status, start_days=1, prefix="r"):
    with factory() as db:
        for i in range(n):
            db.add(
                ErrorEvent(
                    signature=f"{prefix}{i:05d}",
                    component="back",
                    error_type="E",
                    status=status,
                    first_seen=ago(days=start_days, minutes=n - i),
                    last_seen=ago(days=start_days, minutes=n - i),
                )
            )
        db.commit()


def test_row_cap_is_5000_and_removes_oldest_resolved_or_ignored_first(factory):
    _fill(factory, 4000, "nuevo", prefix="n")
    _fill(factory, 1002, "resuelto", prefix="r")
    result = run(factory)
    assert result["capped"] == 2
    left = sigs(factory)
    assert len(left) == 5000
    assert "r00000" not in left and "r00001" not in left and "r00002" in left


def test_at_exactly_the_cap_nothing_is_removed(factory):
    _fill(factory, 5000, "resuelto")
    assert run(factory)["capped"] == 0


def test_cap_never_touches_en_curso_or_reabierto(factory):
    _fill(factory, 2501, "en_curso", prefix="e")
    _fill(factory, 2501, "reabierto", prefix="a")
    result = run(factory)
    assert result["capped"] == 0 and len(sigs(factory)) == 5002


def test_cap_falls_back_to_new_rows_idle_for_90_days(factory):
    _fill(factory, 5001, "nuevo", start_days=91, prefix="n")
    assert run(factory)["capped"] == 1
    assert len(sigs(factory)) == 5000


def test_cap_does_not_touch_new_rows_active_within_90_days(factory):
    _fill(factory, 5001, "nuevo", start_days=85, prefix="n")
    assert run(factory)["capped"] == 0
    assert len(sigs(factory)) == 5001


def test_cap_idle_new_rows_edge_is_exactly_90_days(factory):
    _fill(factory, 4999, "en_curso", prefix="e")
    add(factory, "edge", "nuevo", last=ago(days=90))
    add(factory, "past", "nuevo", last=ago(days=90, seconds=1))
    assert run(factory)["capped"] == 1
    assert "past" not in sigs(factory) and "edge" in sigs(factory)


def test_cap_warns_when_the_excess_cannot_be_removed(factory, caplog):
    _fill(factory, 5005, "en_curso", prefix="e")
    result = run(factory)
    assert result["capped"] == 0 and "sobre el tope" in caplog.text and "quedan 5 " in caplog.text


def test_batch_limits_one_run_to_1000_deletions(factory):
    _fill(factory, 1500, "resuelto", start_days=40)
    result = run(factory)
    assert result["resolved"] == 1000 and len(sigs(factory)) == 500
    assert run(factory)["resolved"] == 500 and sigs(factory) == []


def test_batch_budget_is_shared_with_the_cap_pass(factory):
    _fill(factory, 900, "resuelto", start_days=40, prefix="o")
    _fill(factory, 5300, "ignorado", prefix="i")
    result = run(factory)
    assert result["resolved"] == 900 and result["capped"] == 100
    assert len(sigs(factory)) == 5300 + 900 - 1000


def test_cap_with_no_budget_left_removes_nothing_more(factory):
    _fill(factory, 1000, "resuelto", start_days=40, prefix="o")
    _fill(factory, 5100, "ignorado", prefix="i")
    result = run(factory)
    assert result["resolved"] == 1000 and result["capped"] == 0


def test_run_job_disabled_and_enabled(factory):
    assert er.run_job(session_factory=factory, settings=cfg(error_events_retention_enabled=False)) == {
        "status": "disabled"
    }
    add(factory, "old", "resuelto", resolved=ago(days=99))
    with patch.object(er, "datetime", wraps=datetime) as fake:
        fake.now.return_value = NOW
        result = er.run_job(session_factory=factory, settings=cfg())
    assert result["resolved"] == 1 and sigs(factory) == []


def test_scheduler_registers_the_job_only_when_enabled():
    from app.workers import scheduler as sched

    def jobs(enabled):
        got = {}

        class Fake:
            def add_job(self, func, trigger, id=None, **kw):
                got[id] = (func, trigger, kw)

            def add_listener(self, *a, **k):
                pass

        settings = sched.get_settings().model_copy(update={"error_events_retention_enabled": enabled})
        with (
            patch.object(sched, "BlockingScheduler", return_value=Fake()),
            patch.object(sched, "tenant_contexts", return_value=[]),
            patch("app.workers.dramatiq_app._redis_client", return_value=None),
            patch.object(sched, "get_settings", return_value=settings),
        ):
            sched.build_scheduler()
        return got

    assert "error_events_retention" not in jobs(False)
    func, trigger, kw = jobs(True)["error_events_retention"]
    assert func is er.run_job and trigger == "cron" and (kw["hour"], kw["minute"]) == (4, 50)


def test_cap_keeps_a_new_row_idle_for_89_and_a_half_days(factory):
    _fill(factory, 5000, "en_curso", prefix="e")
    add(factory, "mid", "nuevo", last=ago(days=89, hours=12))
    assert run(factory)["capped"] == 0 and "mid" in sigs(factory)


def test_cap_fallback_respects_the_shared_batch_budget(factory):
    _fill(factory, 900, "resuelto", start_days=40, prefix="o")
    _fill(factory, 50, "ignorado", prefix="i")
    _fill(factory, 5200, "nuevo", start_days=91, prefix="n")
    result = run(factory)
    assert result["resolved"] == 900 and result["capped"] == 100


def test_cap_never_deletes_idle_reabierto_rows(factory):
    _fill(factory, 5000, "en_curso", prefix="e")
    _fill(factory, 3, "reabierto", start_days=120, prefix="a")
    assert run(factory)["capped"] == 0 and len(sigs(factory)) == 5003


def test_dry_run_leaves_everything_even_inside_the_same_session(factory):
    add(factory, "old", "resuelto", resolved=ago(days=99))
    with factory() as db:
        db.add(ErrorEventBucket(signature="old", bucket_start=ago(hours=49), count=1))
        db.commit()
        result = er.run_retention(db, now=NOW, settings=cfg(error_events_retention_dry_run=True))
        assert result["buckets"] == 1 and result["resolved"] == 1
        assert db.scalar(select(func.count()).select_from(ErrorEventBucket)) == 1
        assert db.scalar(select(func.count()).select_from(ErrorEvent)) == 1


def test_dry_run_cap_pass_deletes_nothing_inside_the_same_session(factory):
    _fill(factory, 5003, "resuelto")
    with factory() as db:
        result = er.run_retention(db, now=NOW, settings=cfg(error_events_retention_dry_run=True))
        assert result["capped"] == 3
        assert db.scalar(select(func.count()).select_from(ErrorEvent)) == 5003


def test_batch_removes_the_lowest_ids_first(factory):
    _fill(factory, 1500, "resuelto", start_days=40)
    run(factory)
    left = sigs(factory)
    assert left[0] == "r01000" and left[-1] == "r01499"


def test_no_warning_when_the_excess_is_fully_removed(factory, caplog):
    _fill(factory, 5003, "resuelto")
    assert run(factory)["capped"] == 3
    assert "sobre el tope" not in caplog.text


def test_age_and_cap_in_the_same_run_leave_exactly_the_cap(factory):
    _fill(factory, 300, "resuelto", start_days=40, prefix="o")
    _fill(factory, 5200, "ignorado", prefix="i")
    result = run(factory)
    assert result["resolved"] == 300 and result["capped"] == 200
    assert len(sigs(factory)) == 5000
