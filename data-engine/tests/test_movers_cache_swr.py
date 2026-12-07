"""Stale-while-revalidate acotado de movers_cache.get_or_compute_keyed_swr."""
import threading
import time

import pytest

from app.services import movers_cache as mcache

TTL, STALE = 10.0, 100.0


@pytest.fixture
def clock(monkeypatch):
    state = {"t": 1000.0}
    monkeypatch.setattr(mcache.time, "monotonic", lambda: state["t"])
    monkeypatch.setattr(mcache, "_read_version", lambda: "v1")
    mcache._refreshing.clear()
    yield state
    mcache._refreshing.clear()


def _call(compute, refresh, **kw):
    return mcache.get_or_compute_keyed_swr("k", compute, refresh, ttl=TTL, stale_max=STALE, **kw)


def _wait_idle():
    for _ in range(200):
        if not mcache._refreshing:
            return
        time.sleep(0.01)
    raise AssertionError("refresh no termina")


def test_fresh_entry_served_without_refresh(clock):
    calls = []
    assert _call(lambda: "a", lambda: calls.append(1) or "b") == "a"
    clock["t"] += 5
    assert _call(lambda: "x", lambda: calls.append(1) or "b") == "a"
    assert calls == []


def test_stale_entry_served_instantly_and_refreshed_once(clock):
    _call(lambda: "a", lambda: "b")
    clock["t"] += 20
    gate, started, count = threading.Event(), threading.Event(), []

    def refresh():
        count.append(1)
        started.set()
        gate.wait(2)
        return "b"

    def compute():
        raise AssertionError("no debe bloquear")

    assert _call(compute, refresh) == "a"
    assert started.wait(2)
    assert _call(compute, refresh) == "a"  # single-flight: segunda peticion no lanza otro
    gate.set()
    _wait_idle()
    assert count == [1]
    assert _call(compute, refresh) == "b"


def test_beyond_stale_max_blocks_and_computes(clock):
    _call(lambda: "a", lambda: "b")
    clock["t"] += STALE + 1
    assert _call(lambda: "c", lambda: pytest.fail("no refresh")) == "c"


def test_version_change_never_serves_stale(clock, monkeypatch):
    _call(lambda: "a", lambda: "b")
    clock["t"] += 20
    monkeypatch.setattr(mcache, "_read_version", lambda: "v2")
    assert _call(lambda: "fresh", lambda: pytest.fail("no refresh")) == "fresh"


def test_invalidate_never_serves_stale(clock):
    _call(lambda: "a", lambda: "b")
    clock["t"] += 20
    mcache.invalidate()
    assert _call(lambda: "fresh", lambda: pytest.fail("no refresh")) == "fresh"


def test_refresh_failure_keeps_serving_old_and_backs_off(clock):
    _call(lambda: "a", lambda: "b")
    clock["t"] += 20
    calls = []

    def boom():
        calls.append(1)
        raise RuntimeError("db")

    assert _call(lambda: "x", boom) == "a"
    _wait_idle()
    assert _call(lambda: "x", boom) == "a"  # en backoff: no reintenta
    _wait_idle()
    assert calls == [1]
    clock["t"] += mcache._REFRESH_RETRY_SECONDS + 1
    assert _call(lambda: "x", lambda: "ok") == "a"
    _wait_idle()
    assert _call(lambda: "x", lambda: "no") == "ok"


def test_invalidation_during_refresh_discards_result(clock):
    _call(lambda: "a", lambda: "b")
    clock["t"] += 20
    gate, started = threading.Event(), threading.Event()

    def refresh():
        started.set()
        gate.wait(2)
        return "old-data"

    assert _call(lambda: "x", refresh) == "a"
    assert started.wait(2)
    mcache.invalidate()
    gate.set()
    _wait_idle()
    assert _call(lambda: "fresh", lambda: pytest.fail("no refresh")) == "fresh"
