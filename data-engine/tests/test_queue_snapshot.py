"""El informe interno reutiliza el tick: sin payloads, relecturas ni salud inventada."""
import json
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest

from app.services import queue_watchdog as wd
from scripts import queue_snapshot as cli


def test_reuses_tick_and_only_reads_cached_metrics(monkeypatch):
    client = pytest.importorskip("fakeredis").FakeRedis()
    now = datetime(2026, 12, 12, tzinfo=UTC)
    sample = Mock(wraps=wd.sample_queues)
    monkeypatch.setattr(wd, "sample_queues", sample)
    client.hset("dramatiq:sec.msgs", mapping={"private-id": "private-data", "running-id": "opaque"})
    client.rpush("dramatiq:sec", "private-id")
    client.hset("dramatiq:sec.DQ.msgs", "retry-id", "opaque")
    client.zadd("dramatiq:sec.XQ", {"failed-id": 1})
    client.zadd("dramatiq:__heartbeats__", {"worker-id": int(now.timestamp() * 1000)})
    client.sadd("dramatiq:__acks__.worker-id.sec", "running-id")
    args = dict(namespace="dramatiq", queues=("sec", "yahoo"), now=now)
    first = wd.tick_result(client, **args)
    assert wd.tick_result(client, **args)["sampled"] is False
    sample.assert_called_once()
    raw = client.get(wd.QUEUE_WATCHDOG_RESULT_KEY)
    assert b"-id" not in raw and b"private-data" not in raw and b"opaque" not in raw
    assert 0 < client.ttl(wd.QUEUE_WATCHDOG_RESULT_KEY) <= wd.QUEUE_WATCHDOG_RESULT_TTL_SECONDS
    cached = json.loads(raw)
    cached["queue_metrics"]["sec"]["extra"] = "private-data"
    reader = Mock(spec=["get"])
    reader.get.return_value = json.dumps(cached)
    result = cli.read_snapshot(reader, now=now.timestamp()+20)
    reader.get.assert_called_once_with(wd.QUEUE_WATCHDOG_RESULT_KEY)
    assert result["sample_age_seconds"] == 20
    # El CLI publica solo los contadores y la edad, no replica el snapshot
    # interno: ni no_consumer del watchdog ni campos extra de otros productores.
    report_fields = ("depth", "delayed", "in_flight", "deadletter", "ready_age_seconds")
    assert result["queues"] == {
        name: {key: row[key] for key in report_fields}
        for name, row in first["queue_metrics"].items()
    }
    assert result["queues"]["sec"] == dict(depth=3, delayed=1, deadletter=1, in_flight=1, ready_age_seconds=0)
    assert result["queues"]["yahoo"]["ready_age_seconds"] is None
    client.delete(wd._TICK_LOCK_KEY)
    later = wd.tick_result(client, **{**args, "now": now+timedelta(seconds=300)})
    assert later["queue_metrics"]["sec"]["ready_age_seconds"] == 300


@pytest.mark.parametrize("bad", [
    None, b"not-json", b'{"ts":1000,"queues":1,"stuck":[]}',  # versión anterior
    b'{"ts":1000,"queues":1,"queue_metrics":{}}',
    b'{"ts":1000,"queues":1,"queue_metrics":{"sec":{"depth":-3}}}',
])
def test_bad_cache_returns_no_totals(bad):
    with pytest.raises((KeyError, TypeError, ValueError)):
        cli.read_snapshot(Mock(get=Mock(return_value=bad)), now=1000)


@pytest.mark.parametrize("stamp", [0, 1061, float("nan"), float("inf")])
def test_expired_or_impossible_clock(stamp):
    raw = json.dumps({"ts": stamp, "queues": 1, "queue_metrics": {"sec": {}}})
    with pytest.raises(ValueError, match="caducada"):
        cli.read_snapshot(Mock(get=Mock(return_value=raw)), now=1000)


def test_cli_does_not_expose_redis_error(monkeypatch, capsys):
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    monkeypatch.setattr(cli.redis, "from_url", Mock(side_effect=cli.redis.RedisError("private-error")))
    assert cli.main() == 2
    output = capsys.readouterr()
    assert not output.out
    assert output.err and "private-error" not in output.err


def test_snapshot_failure_preserves_alerts_and_legacy_result(monkeypatch, caplog):
    client = pytest.importorskip("fakeredis").FakeRedis()
    now = datetime(2026, 12, 12, tzinfo=UTC)
    monkeypatch.setattr(wd, "_queue_metrics", Mock(side_effect=RuntimeError("private-error")))
    monkeypatch.setattr(wd, "detect_stuck", Mock(return_value=[{"queue": "sec"}]))
    result = wd.tick_result(client, namespace="dramatiq", queues=("sec",), now=now)
    assert result["sampled"] is True
    assert "queue_metrics" not in result
    cached = json.loads(client.get(wd.QUEUE_WATCHDOG_RESULT_KEY))
    assert cached["stuck"] == result["stuck"] == [{"queue": "sec"}]
    assert "private-error" not in caplog.text
