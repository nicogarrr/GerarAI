"""#6302: la caché fresca caduca a CACHE_TTL_SECONDS; pasada esa hora sirve
stale-while-revalidate acotado (copia anterior con su fetched_at y refresco
en segundo plano) hasta STALE_SERVE_SECONDS, y más allá espera a Yahoo."""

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
        # Media distinta por lectura: distingue copia anterior de refrescada.
        return {
            "records": [],
            "consensus": {"current": 50.0, "mean": 70.0 + len(calls)},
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


async def _get_and_drain_refresh(service, symbol="TTL", **kwargs):
    """get() + esperar los refrescos SWR que haya programado, mismo loop."""
    result = await service.get(symbol, **kwargs)
    pending = list(service._refreshing.values())
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)
    return result


def test_response_cache_serves_within_ttl_and_swr_after_it(env):
    service, clock, calls = env
    first = _get(service)
    clock.now = START + svc.CACHE_TTL_SECONDS - 1
    _get(service)
    assert calls == ["TTL"]
    # Pasada la hora fresca: sirve la copia anterior al instante (mismo
    # fetched_at y misma media, sin disfrazarla de recién obtenida) y el
    # refresco en segundo plano deja la entrada nueva para la siguiente.
    clock.now = START + svc.CACHE_TTL_SECONDS
    stale = asyncio.run(_get_and_drain_refresh(service))
    assert stale.fetched_at == first.fetched_at
    assert stale.consensus.mean == first.consensus.mean
    assert calls == ["TTL", "TTL"]
    clock.now = START + svc.CACHE_TTL_SECONDS + 1
    refreshed = _get(service)  # la entrada nueva sigue vigente
    assert calls == ["TTL", "TTL"]
    assert refreshed.consensus.mean == first.consensus.mean + 1


def test_stale_beyond_serve_window_waits_for_yahoo(env):
    service, clock, calls = env
    first = _get(service)
    clock.now = START + svc.STALE_SERVE_SECONDS
    result = _get(service)
    assert calls == ["TTL", "TTL"]
    assert result.fetched_at == int(clock.now)
    assert result.consensus.mean == first.consensus.mean + 1


def test_failed_refresh_keeps_stale_and_cools_down(env, monkeypatch):
    service, clock, calls = env
    first = _get(service)

    def boom(symbol):
        calls.append(symbol)
        raise RuntimeError("Yahoo down")

    monkeypatch.setattr(svc, "_fetch_sync", boom)
    clock.now = START + svc.CACHE_TTL_SECONDS + 10
    stale = asyncio.run(_get_and_drain_refresh(service))
    assert stale.consensus.mean == first.consensus.mean
    assert calls == ["TTL", "TTL"]
    # Dentro del cooldown, otra lectura sirve la copia sin reintentar Yahoo.
    clock.now += svc.REFRESH_RETRY_COOLDOWN_SECONDS - 1
    again = asyncio.run(_get_and_drain_refresh(service))
    assert again.consensus.mean == first.consensus.mean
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


class _FakeRedis:
    def __init__(self):
        self.store = {}

    def get(self, key):
        return self.store.get(key)

    def setex(self, key, _ttl, value):
        self.store[key] = value


def test_shared_cache_serves_other_worker_without_yahoo(env, monkeypatch):
    # A23: 2 workers uvicorn; el consenso calentado por uno debe servir
    # al otro desde Redis sin repetir la lectura a Yahoo en frío.
    service, _clock, calls = env
    fake = _FakeRedis()
    monkeypatch.setattr(svc, "_redis", lambda: fake)
    first = _get(service, "SHARED")
    assert calls == ["SHARED"]
    other_worker = svc.AnalystTargetsService()
    second = _get(other_worker, "SHARED")
    assert calls == ["SHARED"]
    assert second.consensus is not None
    assert second.consensus.mean == first.consensus.mean
