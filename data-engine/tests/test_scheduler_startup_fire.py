"""Arranque del scheduler: cortos adelantan con jitter; largos se anclan al latido."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.workers import scheduler as sched


class _Fake:
    def __init__(self):
        self.jobs = {}

    def add_job(self, func, trigger, **kwargs):
        self.jobs[kwargs["id"]] = (trigger, kwargs)


def test_short_interval_gets_a_first_fire_within_five_minutes():
    now = datetime(2026, 10, 19, 12, 0, tzinfo=UTC)
    for args in ({"minutes": 15}, {"minutes": 1}, {"hours": 1}, {"minutes": 30, "jitter": 60}):
        first = sched._startup_fire_time(args, now)
        assert first is not None
        interval = sched._interval_seconds(args)
        assert now < first <= now + timedelta(seconds=min(300, interval))


def test_long_interval_does_not_fire_at_startup():
    assert sched._startup_fire_time({"hours": 2}) is None
    assert sched._startup_fire_time({"hours": 6}) is None
    assert sched._startup_fire_time({}) is None


def test_register_sets_next_run_time_only_for_short_intervals(monkeypatch):
    # Ausencia de latido conocida (lectura fiable): comportamiento clasico.
    from app.services import scheduler_heartbeat as hb

    monkeypatch.setattr(hb, "last_run_state", lambda job_id: (None, True))
    fake = _Fake()
    sched._register(fake, lambda: None, "interval", job_id="short", minutes=15)
    sched._register(fake, lambda: None, "interval", job_id="long", hours=6)
    sched._register(fake, lambda: None, "cron", job_id="cron", hour=6, minute=40)
    assert "next_run_time" in fake.jobs["short"][1]
    assert "next_run_time" not in fake.jobs["long"][1]
    assert "next_run_time" not in fake.jobs["cron"][1]


def test_build_scheduler_registers_rss_refresh_with_startup_fire(monkeypatch):
    seen = {}
    orig = sched._register

    def spy(scheduler, func, trigger, *, job_id, **kw):
        orig(scheduler, func, trigger, job_id=job_id, **kw)
        seen[job_id] = (trigger, dict(kw))

    monkeypatch.setattr(sched, "_register", spy)
    sched.build_scheduler(background=True)
    assert "rss_refresh" in seen and seen["rss_refresh"][0] == "interval"


def test_one_minute_job_is_not_delayed_beyond_its_own_interval():
    now = datetime(2026, 10, 19, 12, 0, tzinfo=UTC)
    for _ in range(200):
        first = sched._startup_fire_time({"minutes": 1}, now)
        assert first <= now + timedelta(seconds=60)


def test_real_apscheduler_first_fire_explicit_time_and_interval(monkeypatch):
    from apscheduler.schedulers.background import BackgroundScheduler

    scheduler = BackgroundScheduler(timezone="UTC")
    scheduler.start(paused=True)
    try:
        sched._register(scheduler, lambda: None, "interval", job_id="one_min", minutes=1)
        before = datetime.now(UTC)
        job = scheduler.get_job("one_min")
        assert job.next_run_time is not None
        assert job.next_run_time <= before + timedelta(seconds=61)
        # El siguiente disparo mantiene el intervalo de 1 min desde el primero,
        # mas el jitter anti-manada por defecto (intervalo/6 -> 10 s en 1 min).
        nxt = job.trigger.get_next_fire_time(job.next_run_time, job.next_run_time)
        assert timedelta(minutes=1) <= nxt - job.next_run_time <= timedelta(minutes=1, seconds=10)

        explicit = datetime.now(UTC) + timedelta(hours=3)
        sched._register(
            scheduler, lambda: None, "interval", job_id="explicit", minutes=15, next_run_time=explicit
        )
        assert scheduler.get_job("explicit").next_run_time == explicit
    finally:
        scheduler.shutdown(wait=False)


def test_real_apscheduler_runs_the_job_at_startup_and_again_per_interval():
    import time

    from apscheduler.schedulers.background import BackgroundScheduler

    calls = []
    scheduler = BackgroundScheduler(timezone="UTC")
    sched._register(scheduler, lambda: calls.append(time.monotonic()), "interval", job_id="fast", seconds=2)
    scheduler.start()
    try:
        time.sleep(5.5)
    finally:
        scheduler.shutdown(wait=False)
    assert len(calls) >= 2, calls
    assert calls[1] - calls[0] >= 1.5


def test_startup_fire_respects_recent_heartbeat():
    """Anti-manada: si el job corrio dentro de su cadencia, el reinicio
    (deploy) no lo re-dispara en 30-300 s; toca en ultima corrida +
    intervalo (con escalonado corto), como si no hubiera reinicio."""
    now = datetime(2026, 12, 15, 9, 32, tzinfo=UTC)
    last = now - timedelta(minutes=2)
    first = sched._startup_fire_time({"minutes": 15}, now, last_run_at=last)
    due = last + timedelta(minutes=15)
    assert due <= first <= due + timedelta(seconds=60)


def test_startup_fire_still_covers_real_gap():
    """Sin latido o con la cadencia vencida durante la parada, el adelanto
    clasico de arranque se mantiene (no se pierde el tick)."""
    now = datetime(2026, 12, 15, 9, 32, tzinfo=UTC)
    overdue = now - timedelta(hours=2)
    for last in (None, overdue):
        first = sched._startup_fire_time({"minutes": 15}, now, last_run_at=last)
        assert now < first <= now + timedelta(seconds=300)


def test_long_interval_anchors_to_heartbeat_across_deploys():
    """news_refresh (2 h) no reinicia su contador en cada deploy: si corrio
    hace 90 min, el primer disparo tras el reinicio toca en 30 min (ultima
    corrida + intervalo), no dentro de otras 2 h. Sin anclaje, desplegar
    mas a menudo que la cadencia dejaba el job sin disparar nunca y
    readiness degradado por heartbeat_stale_news_refresh (2026-12-15)."""
    now = datetime(2026, 12, 15, 19, 41, tzinfo=UTC)
    last = now - timedelta(minutes=90)
    first = sched._startup_fire_time({"hours": 2}, now, last_run_at=last)
    due = last + timedelta(hours=2)
    assert due <= first <= due + timedelta(seconds=60)


def test_long_interval_overdue_catches_up_staggered():
    """Cadencia larga ya vencida al arrancar: una corrida de recuperacion
    escalonada en 2-15 min, ni rafaga inmediata ni otro intervalo entero."""
    now = datetime(2026, 12, 15, 19, 41, tzinfo=UTC)
    last = now - timedelta(minutes=150)
    for _ in range(50):
        first = sched._startup_fire_time({"hours": 2}, now, last_run_at=last)
        assert now + timedelta(seconds=120) <= first <= now + timedelta(seconds=900)


def test_long_interval_without_heartbeat_still_waits():
    """Sin latido legible no hay cadencia que preservar: los largos pesados
    no disparan en el primer arranque (comportamiento clasico)."""
    now = datetime(2026, 12, 15, 19, 41, tzinfo=UTC)
    assert sched._startup_fire_time({"hours": 2}, now, last_run_at=None) is None
    assert sched._startup_fire_time({"hours": 6}, now, last_run_at=None) is None


@pytest.mark.parametrize("interval", [{"minutes": 15}, {"hours": 2}])
def test_future_heartbeat_beyond_readiness_tolerance_is_absent_for_startup(monkeypatch, interval):
    monkeypatch.setattr(sched.random, "uniform", lambda low, high: low)
    now = datetime(2026, 12, 15, 19, 41, tzinfo=UTC)
    future = now + timedelta(minutes=5, microseconds=1)
    without_heartbeat = sched._startup_fire_time(interval, now)
    assert sched._startup_fire_time(interval, now, last_run_at=future) == without_heartbeat


def test_heartbeat_at_readiness_tolerance_still_anchors_the_long_interval(monkeypatch):
    monkeypatch.setattr(sched.random, "uniform", lambda low, high: low)
    now = datetime(2026, 12, 15, 19, 41, tzinfo=UTC)
    heartbeat = now + timedelta(minutes=5)
    assert sched._startup_fire_time({"hours": 2}, now, last_run_at=heartbeat) == heartbeat + timedelta(hours=2)


def test_long_interval_unknown_heartbeat_catches_up_staggered():
    """Latido ilegible al arrancar (Redis aun sin listo en el deploy) no es
    ausencia: esperar otro intervalo entero repite la famelica de
    news_refresh con deploys mas frecuentes que su cadencia de 2 h y
    readiness degradado por heartbeat_stale_news_refresh (2026-12-15)."""
    now = datetime(2026, 12, 15, 21, 12, tzinfo=UTC)
    for _ in range(50):
        first = sched._startup_fire_time(
            {"hours": 2}, now, last_run_at=None, heartbeat_unknown=True
        )
        assert now + timedelta(seconds=120) <= first <= now + timedelta(seconds=900)


def test_register_long_interval_unknown_heartbeat_gets_catchup(monkeypatch):
    from app.services import scheduler_heartbeat as hb

    monkeypatch.setattr(hb, "last_run_state", lambda job_id: (None, False))
    fake = _Fake()
    sched._register(fake, lambda: None, "interval", job_id="news_refresh", hours=2)
    assert "next_run_time" in fake.jobs["news_refresh"][1]
