"""#6302 (solo tests): la caché del lote Yahoo crudo y la de la respuesta caducan a CACHE_TTL_SECONDS."""

from __future__ import annotations

import asyncio
import time as real_time
from types import SimpleNamespace

import pytest

from app.services import analyst_targets_service as svc

START = 1_800_000_000.0


class Clock:
    def __init__(self) -> None:
        self.now = START

    def time(self) -> float:
        return self.now


@pytest.fixture
def env(monkeypatch):
    clock = Clock()
    calls: list[str] = []

    def fetch(symbol):
        calls.append(symbol)
        return {
            "records": [],
            "consensus": {"current": 50.0, "mean": 70.0},
            "currency": "USD",
        }

    async def no_press(*_args, **_kwargs):
        return []

    import app.services.analyst_targets_press as press

    monkeypatch.setattr(svc, "_fetch_sync", fetch)
    monkeypatch.setattr(press, "fetch_press_targets", no_press)
    monkeypatch.setattr(svc, "time", SimpleNamespace(time=clock.time, monotonic=real_time.monotonic))
    return svc.AnalystTargetsService(), clock, calls


def _get(service, symbol="TTL", **kwargs):
    return asyncio.run(service.get(symbol, **kwargs))


def test_ttl_is_one_hour():
    assert svc.CACHE_TTL_SECONDS == 3600


def test_response_cache_serves_within_ttl_and_refetches_after_it(env):
    service, clock, calls = env
    _get(service)
    clock.now = START + svc.CACHE_TTL_SECONDS - 1
    _get(service)
    assert calls == ["TTL"]
    clock.now = START + svc.CACHE_TTL_SECONDS
    _get(service)
    assert calls == ["TTL", "TTL"]
    clock.now = START + svc.CACHE_TTL_SECONDS + 1
    _get(service)  # la entrada nueva (t = START+TTL) sigue vigente
    assert calls == ["TTL", "TTL"]


def test_raw_batch_is_shared_within_ttl_between_press_and_no_press(env):
    service, clock, calls = env
    _get(service)
    clock.now = START + svc.CACHE_TTL_SECONDS - 1
    _get(service, press=True)
    assert calls == ["TTL"]


def test_raw_batch_expires_after_ttl_and_is_requested_again(env):
    service, clock, calls = env
    _get(service)
    clock.now = START + svc.CACHE_TTL_SECONDS + 1
    _get(service, press=True)  # otra variante: solo cuenta la caché del lote crudo
    assert calls == ["TTL", "TTL"]


def test_raw_batch_expires_exactly_at_ttl(env):
    service, clock, calls = env
    _get(service)
    clock.now = START + svc.CACHE_TTL_SECONDS
    _get(service, press=True)
    assert calls == ["TTL", "TTL"]


def test_each_symbol_has_its_own_entries(env):
    service, clock, calls = env
    _get(service, "AAA")
    _get(service, "BBB")
    _get(service, "AAA")
    assert calls == ["AAA", "BBB"]
