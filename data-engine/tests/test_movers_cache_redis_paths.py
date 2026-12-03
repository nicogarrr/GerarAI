"""Rutas de movers_cache sin Redis real: versión, caída, carrera tras el lock."""

from __future__ import annotations

import time

import pytest

from app.services import movers_cache as mc


class _Client:
    def __init__(self, value=None, boom=False):
        self.value, self.boom, self.incr_calls = value, boom, 0

    def get(self, key):
        if self.boom:
            raise RuntimeError("redis down")
        return self.value

    def incr(self, key):
        if self.boom:
            raise RuntimeError("redis down")
        self.incr_calls += 1


@pytest.fixture(autouse=True)
def _clean():
    mc.clear_local()
    yield
    mc.clear_local()


@pytest.fixture
def downs(monkeypatch):
    calls = []
    monkeypatch.setattr(mc, "_redis_down", lambda: calls.append(1))
    return calls


def test_read_version_without_client(monkeypatch):
    monkeypatch.setattr(mc, "_redis", lambda: None)
    assert mc._read_version() is None


@pytest.mark.parametrize(("raw", "expected"), [(None, "0"), (b"7", "7"), (9, "9"), ("3", "3")])
def test_read_version_values(monkeypatch, raw, expected):
    monkeypatch.setattr(mc, "_redis", lambda: _Client(raw))
    assert mc._read_version() == expected


def test_read_version_error_marks_redis_down(monkeypatch, downs):
    monkeypatch.setattr(mc, "_redis", lambda: _Client(boom=True))
    assert mc._read_version() is None
    assert downs == [1]


def test_bump_version_paths(monkeypatch, downs):
    monkeypatch.setattr(mc, "_redis", lambda: None)
    mc._bump_version()
    client = _Client()
    monkeypatch.setattr(mc, "_redis", lambda: client)
    mc._bump_version()
    assert client.incr_calls == 1
    monkeypatch.setattr(mc, "_redis", lambda: _Client(boom=True))
    mc._bump_version()
    assert downs == [1]


class _FillOnEnter:
    """Lock que, al entrar, simula que otra petición ya rellenó la caché."""

    def __init__(self, fill):
        self.fill = fill

    def __enter__(self):
        self.fill()

    def __exit__(self, *exc):
        return False


def test_plain_cache_second_check_after_lock(monkeypatch):
    monkeypatch.setattr(mc, "_read_version", lambda: "v")

    def fill():
        mc._entry = {"at": time.monotonic(), "version": "v", "value": "otro"}

    monkeypatch.setattr(mc, "_compute_lock", _FillOnEnter(fill))
    assert mc.get_or_compute(lambda: pytest.fail("no debe recalcular")) == "otro"


def test_keyed_cache_second_check_after_lock(monkeypatch):
    monkeypatch.setattr(mc, "_read_version", lambda: "v")

    def fill():
        mc._entry_by_key["k"] = {"at": time.monotonic(), "version": "v", "value": "otro"}

    monkeypatch.setattr(mc, "_nested_compute_lock", _FillOnEnter(fill))
    assert mc.get_or_compute_keyed("k", lambda: pytest.fail("no"), nested=True) == "otro"


def test_keyed_value_not_stored_when_invalidated_during_compute(monkeypatch):
    monkeypatch.setattr(mc, "_read_version", lambda: "v")
    monkeypatch.setattr(mc, "_bump_version", lambda: None)

    def compute():
        mc.invalidate()
        return "viejo"

    assert mc.get_or_compute_keyed("k", compute) == "viejo"
    assert "k" not in mc._entry_by_key
