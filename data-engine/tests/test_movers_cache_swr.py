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
    mcache._refresh_failed_at.clear()
    yield state
    mcache._refreshing.clear()
    mcache._refresh_failed_at.clear()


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


class _HookLock:
    """RLock que ejecuta `hook` UNA vez justo antes de la n-esima adquisicion."""

    def __init__(self, hook, nth):
        self._lock = threading.RLock()
        self._hook, self._nth, self._count = hook, nth, 0

    def __enter__(self):
        self._count += 1
        if self._count == self._nth and self._hook:
            hook, self._hook = self._hook, None
            hook()
        self._lock.acquire()
        return self

    def __exit__(self, *exc):
        self._lock.release()
        return False


@pytest.mark.parametrize("nth", [1, 2, 3])
def test_invalidate_between_read_and_decision_never_returns_prewrite_value(clock, monkeypatch, nth):
    """Carrera exacta del auditor: invalidate() justo antes de la n-esima adquisicion
    del lock EN EL HILO DE LA PETICION (entre leer la entrada y decidir servir stale
    en el codigo antiguo). Se mira el valor DEVUELTO: PRE-WRITE solo es valido si la
    invalidacion no habia terminado cuando se devolvio."""
    _call(lambda: "PRE-WRITE", lambda: "REFRESH")
    clock["t"] += 20
    caller = threading.current_thread()
    state = {"done": False}

    def hook():
        if threading.current_thread() is caller:
            mcache.invalidate()
            state["done"] = True

    monkeypatch.setattr(mcache, "_lock", _HookLock(hook, nth))
    result = _call(lambda: "POST-WRITE", lambda: "REFRESH")
    done_at_return = state["done"]
    _wait_idle()
    if result == "PRE-WRITE":
        assert not done_at_return, "servido un valor previo a una invalidacion ya completada"
    else:
        assert result == "POST-WRITE"


def test_refresh_spawned_before_invalidate_is_discarded(clock):
    """Invalidacion despues de decidir servir stale y antes de que el refresco termine."""
    _call(lambda: "PRE-WRITE", lambda: "x")
    clock["t"] += 20
    gate, started = threading.Event(), threading.Event()

    def refresh():
        started.set()
        gate.wait(2)
        return "REFRESH"

    assert _call(lambda: "n", refresh) == "PRE-WRITE"
    assert started.wait(2)
    mcache.invalidate()
    gate.set()
    _wait_idle()
    assert mcache._entry_by_key.get("k") is None


def test_local_invalidation_forces_blocking_compute_in_stale_window(clock):
    """Redis caido: la escritura local sube solo la generacion (la version queda
    igual). En la ventana stale NO se sirve el valor viejo: calculo bloqueante."""
    assert _call(lambda: "viejo", lambda: "refrescado") == "viejo"
    clock["t"] += 20  # TTL(10) < edad < stale_max(100): ventana stale
    mcache._generation += 1  # invalidacion local sin cambio de version
    assert _call(lambda: "fresco", lambda: "refrescado") == "fresco"
