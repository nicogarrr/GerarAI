"""Lease de consumidor por cola (consumer_health): polling, no solo PID vivo.

Redis falso en memoria: el contrato es zadd/zscore/zrem/time, sin servidor.
La admision KPI con Redis real sigue cubierta en test_kpi_consumer_health.
"""
from unittest.mock import MagicMock

import pytest

from app.workers import consumer_health as health


class FakeRedis:
    def __init__(self, now=1_000_000):
        self.now = now
        self.zsets: dict[str, dict[str, float]] = {}
        self.zadd_calls = 0
        self.fail_zadd = False
        self.fail_zrem = False

    def time(self):
        return (self.now, 0)

    def zadd(self, key, mapping):
        self.zadd_calls += 1
        if self.fail_zadd:
            raise ConnectionError("redis caido")
        self.zsets.setdefault(key, {}).update(mapping)

    def zscore(self, key, member):
        return self.zsets.get(key, {}).get(member)

    def zrem(self, key, member):
        if self.fail_zrem:
            raise ConnectionError("redis caido")
        self.zsets.get(key, {}).pop(member, None)


def _consumer(client, tmp_path, monkeypatch, queue="thesis", side_effect=None):
    monkeypatch.setattr(health, "TOKEN_PATH", tmp_path / "token")
    raw = MagicMock()
    raw.__next__.side_effect = side_effect if side_effect is not None else [None, None, None]
    return health.LeaseConsumer(raw, client, "dramatiq", "own-worker", queue), raw


def test_poll_publishes_lease_only_for_own_queue_and_token(tmp_path, monkeypatch):
    client = FakeRedis()
    consumer, raw = _consumer(client, tmp_path, monkeypatch)
    assert next(consumer) is None  # idle tambien es polling sano
    assert health.healthy(client, "dramatiq", "own-worker", "thesis")
    assert not health.healthy(client, "dramatiq", "other-worker", "thesis")
    assert not health.healthy(client, "dramatiq", "own-worker", "prices")
    assert health.TOKEN_PATH.read_text() == "own-worker"
    assert consumer.ack == raw.ack  # delegacion al consumidor nativo
    consumer.close()
    assert not health.healthy(client, "dramatiq", "own-worker", "thesis")
    raw.close.assert_called_once()


def test_lease_refresh_is_throttled_under_traffic(tmp_path, monkeypatch):
    client = FakeRedis()
    consumer, _raw = _consumer(client, tmp_path, monkeypatch, queue="prices")
    clock = [1000.0]
    monkeypatch.setattr(health.time, "monotonic", lambda: clock[0])
    next(consumer)
    clock[0] += health.REFRESH_SECONDS - 1
    next(consumer)
    assert client.zadd_calls == 1  # sin 2 round-trips por mensaje
    clock[0] += 2
    next(consumer)
    assert client.zadd_calls == 2


def test_lease_failure_never_breaks_consumption_or_close(tmp_path, monkeypatch):
    client = FakeRedis()
    client.fail_zadd = True
    consumer, raw = _consumer(client, tmp_path, monkeypatch, side_effect=["message"])
    assert next(consumer) == "message"  # fail-open: el trabajo se entrega
    client.fail_zrem = True
    consumer.close()  # ni cerrar debe fallar por el lease
    raw.close.assert_called_once()


def test_broken_poll_does_not_renew_lease(tmp_path, monkeypatch):
    client = FakeRedis()
    consumer, _raw = _consumer(
        client, tmp_path, monkeypatch, side_effect=[RuntimeError("broken poll")])
    with pytest.raises(RuntimeError, match="broken poll"):
        next(consumer)
    assert client.zadd_calls == 0
    assert not health.healthy(client, "dramatiq", "own-worker", "thesis")


def test_healthcheck_requires_fresh_lease_for_every_queue(tmp_path, monkeypatch):
    client = FakeRedis()
    path = tmp_path / "token"
    monkeypatch.setattr(health, "TOKEN_PATH", path)
    monkeypatch.setattr("redis.Redis.from_url", lambda *a, **kw: client)
    assert health.main([]) == 1  # sin colas no se afirma salud
    assert health.main(["alerts", "computed"]) == 1  # sin token local
    path.write_text("own-worker")
    client.zadd("dramatiq:alerts:consumers", {"own-worker": client.now})
    assert health.main(["alerts", "computed"]) == 1  # falta computed
    client.zadd("dramatiq:computed:consumers", {"own-worker": client.now})
    assert health.main(["alerts", "computed"]) == 0
    client.zadd("dramatiq:computed:consumers", {"own-worker": client.now - 61})
    assert health.main(["alerts", "computed"]) == 1  # lease caducado
    client.zadd("dramatiq:computed:consumers", {"other-worker": client.now})
    assert health.main(["alerts", "computed"]) == 1  # otro worker no lo pasa


def test_kpi_shim_keeps_same_redis_key_and_defaults(tmp_path, monkeypatch):
    from app.workers import kpi_consumer_health as kpi

    assert kpi.consumer_key("dramatiq") == "dramatiq:kpis:consumers"
    client = FakeRedis()
    monkeypatch.setattr(health, "TOKEN_PATH", tmp_path / "token")
    raw = MagicMock()
    raw.__next__.side_effect = [None]
    consumer = kpi.KPIConsumer(raw, client, "dramatiq", "own-worker")
    assert next(consumer) is None
    assert kpi.healthy(client, "dramatiq", "own-worker")
    consumer.close()
