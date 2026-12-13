"""Catch-up de jobs semanales/mensuales perdidos (timers del domingo).

El jobstore es en memoria: si el scheduler esta parado a la hora del
domingo, al arrancar APScheduler salta al domingo siguiente y la semana
se pierde entera. _register adelanta una corrida escalonada si la ultima
ocurrencia cayo dentro de la ventana de gracia y no consta latido
posterior, y da a esos jobs un misfire_grace_time acorde a su cadencia.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.workers import scheduler as sched

# Domingo 2026-12-13 05:10 UTC = splits_tracked_weekly.
SUNDAY_JOB = {"day_of_week": "sun", "hour": 5, "minute": 10, "jitter": 600}
OCCURRENCE = datetime(2026, 12, 13, 5, 10, tzinfo=UTC)


def test_last_occurrence_sunday_from_monday():
    now = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)  # lunes
    assert sched._last_cron_occurrence(SUNDAY_JOB, now) == OCCURRENCE


def test_last_occurrence_before_todays_slot_is_last_week():
    now = datetime(2026, 12, 13, 4, 0, tzinfo=UTC)  # domingo, antes de las 05:10
    assert sched._last_cron_occurrence(SUNDAY_JOB, now) == OCCURRENCE - timedelta(days=7)


def test_catchup_fires_when_no_heartbeat_after_occurrence():
    now = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
    fire = sched._catchup_fire_time(
        "splits_tracked_weekly", SUNDAY_JOB, now=now, last_run=lambda _id: None
    )
    assert fire is not None
    assert now + timedelta(seconds=60) <= fire <= now + timedelta(seconds=900)


def test_catchup_skips_when_heartbeat_covers_occurrence():
    now = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
    seen = OCCURRENCE + timedelta(minutes=3)
    assert (
        sched._catchup_fire_time(
            "splits_tracked_weekly", SUNDAY_JOB, now=now, last_run=lambda _id: seen
        )
        is None
    )


def test_catchup_skips_outside_grace_window():
    # Miercoles: la ocurrencia del domingo ya tiene >48 h; no se resucita.
    now = datetime(2026, 12, 16, 9, 0, tzinfo=UTC)
    assert (
        sched._catchup_fire_time(
            "splits_tracked_weekly", SUNDAY_JOB, now=now, last_run=lambda _id: None
        )
        is None
    )


def test_daily_and_weekday_range_crons_never_catchup():
    now = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
    for args in (
        {"hour": 6, "minute": 30},
        {"day_of_week": "mon-fri", "hour": 22, "minute": 30},
        {"day_of_week": "sun", "hour": "5", "minute": 10},
    ):
        assert sched._cron_period_seconds(args) is None
        assert (
            sched._catchup_fire_time("x", args, now=now, last_run=lambda _id: None)
            is None
        )


def test_monthly_occurrence_and_catchup():
    args = {"day": 1, "hour": 22, "minute": 30}
    now = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)
    assert sched._last_cron_occurrence(args, now) == datetime(
        2026, 12, 1, 22, 30, tzinfo=UTC
    )
    assert (
        sched._catchup_fire_time("propicks_snapshot_monthly", args, now=now,
                                 last_run=lambda _id: None)
        is not None
    )
    # Antes del dia 1 de diciembre, la ocurrencia es la del 1 de noviembre.
    early = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    assert sched._last_cron_occurrence(args, early) == datetime(
        2026, 11, 1, 22, 30, tzinfo=UTC
    )


class _Fake:
    def __init__(self):
        self.jobs = {}

    def add_job(self, func, trigger, **kwargs):
        self.jobs[kwargs["id"]] = (trigger, kwargs)


def test_register_weekly_gets_long_misfire_grace_daily_keeps_default(monkeypatch):
    monkeypatch.setattr(sched, "_catchup_fire_time", lambda *a, **kw: None)
    fake = _Fake()
    sched._register(fake, lambda: None, "cron", job_id="weekly", **SUNDAY_JOB)
    sched._register(fake, lambda: None, "cron", job_id="daily", hour=6, minute=30)
    sched._register(fake, lambda: None, "cron", job_id="monthly",
                    day=1, hour=22, minute=30)
    assert fake.jobs["weekly"][1]["misfire_grace_time"] == 48 * 3600
    assert fake.jobs["daily"][1]["misfire_grace_time"] == 900
    assert fake.jobs["monthly"][1]["misfire_grace_time"] == 7 * 86400


def test_register_explicit_misfire_grace_wins_without_typeerror(monkeypatch):
    monkeypatch.setattr(sched, "_catchup_fire_time", lambda *a, **kw: None)
    fake = _Fake()
    sched._register(fake, lambda: None, "cron", job_id="weekly",
                    misfire_grace_time=123, **SUNDAY_JOB)
    assert fake.jobs["weekly"][1]["misfire_grace_time"] == 123


def test_register_sets_catchup_next_run_time(monkeypatch):
    fire = datetime(2026, 12, 14, 9, 5, tzinfo=UTC)
    monkeypatch.setattr(sched, "_catchup_fire_time", lambda *a, **kw: fire)
    fake = _Fake()
    sched._register(fake, lambda: None, "cron", job_id="weekly", **SUNDAY_JOB)
    assert fake.jobs["weekly"][1]["next_run_time"] == fire
