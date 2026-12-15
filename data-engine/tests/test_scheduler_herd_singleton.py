"""Anti-manada tras deploy + singleton del scheduler.

Medido 2026-12-15 en produccion: al arrancar (deploy main-e07e90b6,
09:30 UTC) los 27 jobs de intervalo <=1 h dispararon en 30-300 s, cada
uno con fan-out a 18 tenants, aunque hubieran corrido minutos antes del
deploy. Y nada en codigo impedia dos schedulers disparando a la vez.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.workers import scheduler as sched

NOW = datetime(2026, 12, 15, 9, 30, tzinfo=UTC)


def test_startup_fire_suppressed_when_job_ran_recently():
    # Corrio hace 2 min con cadencia 15 min: nada que recuperar al
    # arrancar; el primer disparo es cuando tocaba (+ jitter acotado).
    first = sched._startup_fire_time(
        {"minutes": 15}, NOW, last_run_at=NOW - timedelta(minutes=2)
    )
    assert first is not None
    assert NOW + timedelta(minutes=13) <= first <= NOW + timedelta(minutes=16)


def test_startup_fire_kept_when_job_is_overdue():
    # Scheduler parado 2 h con cadencia 15 min: adelanto escalonado.
    first = sched._startup_fire_time(
        {"minutes": 15}, NOW, last_run_at=NOW - timedelta(hours=2)
    )
    assert first is not None
    assert NOW < first <= NOW + timedelta(seconds=300)


def test_startup_fire_without_heartbeat_keeps_legacy_window():
    first = sched._startup_fire_time({"hours": 1}, NOW, last_run_at=None)
    assert first is not None
    assert NOW < first <= NOW + timedelta(seconds=300)


def test_register_defers_first_fire_using_heartbeat(monkeypatch):
    import app.services.scheduler_heartbeat as heartbeat

    monkeypatch.setattr(
        heartbeat,
        "last_run",
        lambda job_id: datetime.now(UTC) - timedelta(minutes=1),
    )

    class Fake:
        def __init__(self):
            self.jobs = {}

        def add_job(self, func, trigger, **kwargs):
            self.jobs[kwargs["id"]] = kwargs

    fake = Fake()
    sched._register(fake, lambda: None, "interval", job_id="rss_refresh", minutes=15)
    # _startup_fire_time usa datetime.now(UTC) real; solo fijamos que el
    # primer disparo no cae en la ventana de arranque (30-300 s desde el
    # latido de hace 1 min tocaria dentro de ~14 min, no ahora).
    first = fake.jobs["rss_refresh"]["next_run_time"]
    assert first > datetime.now(UTC) + timedelta(minutes=5)


class _FakeRedis:
    def __init__(self, held_by_other: bool = False):
        self.store: dict[str, str] = {}
        if held_by_other:
            self.store[sched.SINGLETON_KEY] = "otro"
        self.evals: list[tuple] = []

    def set(self, key, value, nx=False, ex=None):
        if nx and key in self.store:
            return False
        self.store[key] = value
        return True

    def eval(self, script, numkeys, key, token, *args):
        self.evals.append((script, key, token))
        if self.store.get(key) != token:
            return 0
        if "del" in script:
            del self.store[key]
        return 1


def test_singleton_lease_acquire_renew_release():
    client = _FakeRedis()
    lease = sched._acquire_singleton_lease(client, sleep=lambda s: None)
    assert lease is not None
    assert lease.renew_once() is True
    lease.release()
    assert sched.SINGLETON_KEY not in client.store


def test_singleton_standby_waits_until_lease_freed():
    client = _FakeRedis(held_by_other=True)
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        client.store.pop(sched.SINGLETON_KEY, None)  # el titular muere

    lease = sched._acquire_singleton_lease(client, sleep=sleep)
    assert lease is not None
    assert waits == [sched.SINGLETON_STANDBY_POLL_SECONDS]


def test_singleton_lease_loss_is_detected():
    client = _FakeRedis()
    lease = sched._acquire_singleton_lease(client, sleep=lambda s: None)
    assert lease is not None
    client.store[sched.SINGLETON_KEY] = "relevo"
    assert lease.renew_once() is False
    assert lease.lost is True
    # Liberar tras perderlo no borra el lease del nuevo titular.
    lease.release()
    assert client.store[sched.SINGLETON_KEY] == "relevo"


def test_singleton_fail_open_when_redis_down():
    class Down:
        def set(self, *args, **kwargs):
            raise ConnectionError("redis caido")

    assert sched._acquire_singleton_lease(Down(), sleep=lambda s: None) is None
