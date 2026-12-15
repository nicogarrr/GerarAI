"""A cache hit must not claim the source was fetched again.

A failed or timed-out refresh serves the dated copy as partial
(``stale``), never as a fresh success and never as an empty result
while a dated copy exists.
"""
import asyncio
from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock

import httpx
import pytest

from app.services import macro_calendar_service as svc


@pytest.fixture
def clock(monkeypatch):
    state = {"now": datetime(2026, 11, 13, 12, tzinfo=UTC), "mono": 100.0}

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return state["now"]

    monkeypatch.setattr(svc, "datetime", Clock)
    monkeypatch.setattr(svc.time, "monotonic", lambda: state["mono"])
    svc.clear_cache()
    yield state
    svc.clear_cache()


def sources(monkeypatch):
    fomc = AsyncMock(return_value=[{"date": "2026-12-09", "start_date": "2026-12-08", "projections": True}])
    bls = AsyncMock(return_value=[{"date": "2026-12-10", "title": "Consumer Price Index", "time_et": "08:30"}])
    monkeypatch.setattr(svc.connector, "fetch_fomc", fomc)
    monkeypatch.setattr(svc.connector, "fetch_bls", bls)
    return fomc, bls


def read(**kwargs):
    return asyncio.run(svc.get_macro_events(date(2026, 11, 13), date(2026, 12, 9), **kwargs))


def test_hot_cache_preserves_source_fetch_time(clock, monkeypatch):
    fomc, bls = sources(monkeypatch)
    first = read()
    clock["now"] += timedelta(hours=1)
    clock["mono"] += 3600
    second = read()
    assert fomc.await_count == bls.await_count == 1
    assert [row["fetched_at"] for row in second["sources"]] == [row["fetched_at"] for row in first["sources"]]
    assert first["events"] == second["events"]


def test_expired_cache_records_new_fetch_time(clock, monkeypatch):
    fomc, bls = sources(monkeypatch)
    first = read()
    clock["now"] += timedelta(seconds=svc.CACHE_TTL_SECONDS)
    clock["mono"] += svc.CACHE_TTL_SECONDS
    second = read()
    assert fomc.await_count == bls.await_count == 2
    assert all(row["fetched_at"] == clock["now"].isoformat() for row in second["sources"])
    assert second["sources"][0]["fetched_at"] != first["sources"][0]["fetched_at"]


def test_injected_client_still_bypasses_cache(clock, monkeypatch):
    fomc, bls = sources(monkeypatch)
    read(client=object())
    clock["now"] += timedelta(minutes=5)
    second = read(client=object())
    assert fomc.await_count == bls.await_count == 2
    assert all(row["fetched_at"] == clock["now"].isoformat() for row in second["sources"])
    assert not svc._cache


def test_failed_refresh_serves_dated_copy_as_partial_not_fresh(clock, monkeypatch):
    fomc, bls = sources(monkeypatch)
    first = read()
    clock["now"] += timedelta(seconds=svc.CACHE_TTL_SECONDS)
    clock["mono"] += svc.CACHE_TTL_SECONDS
    fomc.side_effect = httpx.ConnectError("offline")
    second = read()
    assert [row["status"] for row in second["sources"]] == ["partial", "ready"]
    assert second["sources"][0]["stale"] is True
    # La fecha es la de la copia guardada, no la del intento fallido.
    assert second["sources"][0]["fetched_at"] == first["sources"][0]["fetched_at"]
    assert any(event["kind"] == "fomc" for event in second["events"])


def test_empty_refresh_does_not_overwrite_dated_copy(clock, monkeypatch):
    fomc, bls = sources(monkeypatch)
    first = read()
    clock["now"] += timedelta(seconds=svc.CACHE_TTL_SECONDS)
    clock["mono"] += svc.CACHE_TTL_SECONDS
    fomc.return_value = []
    second = read()
    assert second["sources"][0]["status"] == "partial"
    assert second["sources"][0]["stale"] is True
    assert second["sources"][0]["fetched_at"] == first["sources"][0]["fetched_at"]
    assert any(event["kind"] == "fomc" for event in second["events"])
    # El vacío no se cachea: la siguiente visita reintenta la fuente.
    fomc.return_value = [{"date": "2026-12-09", "start_date": "2026-12-08", "projections": True}]
    third = read()
    assert third["sources"][0]["status"] == "ready"
    assert third["sources"][0]["stale"] is False


def test_slow_refresh_times_out_to_dated_copy_and_shares_one_fetch(monkeypatch):
    import time as time_module

    svc.clear_cache()
    fetched = "2026-11-13T12:00:00+00:00"
    old = time_module.monotonic() - svc.CACHE_TTL_SECONDS - 1
    svc._cache["Reserva Federal (FOMC)"] = (
        old,
        [{"date": "2026-12-09", "start_date": "2026-12-08", "projections": True}],
        fetched,
    )
    calls = {"fomc": 0}

    async def slow_fomc(agent, client):
        calls["fomc"] += 1
        await asyncio.sleep(0.2)
        return [{"date": "2026-12-09", "start_date": "2026-12-08", "projections": False}]

    async def fast_bls(agent, client):
        return [{"date": "2026-12-10", "title": "Consumer Price Index", "time_et": "08:30"}]

    monkeypatch.setattr(svc.connector, "fetch_fomc", slow_fomc)
    monkeypatch.setattr(svc.connector, "fetch_bls", fast_bls)
    monkeypatch.setattr(svc, "SOURCE_WAIT_SECONDS", 0.01)
    try:
        async def both():
            return await asyncio.gather(
                svc.get_macro_events(date(2026, 11, 13), date(2026, 12, 9)),
                svc.get_macro_events(date(2026, 11, 13), date(2026, 12, 9)),
            )

        first, second = asyncio.run(both())
        # Dos peticiones concurrentes, una sola recarga en vuelo.
        assert calls["fomc"] == 1
        for result in (first, second):
            assert result["sources"][0]["status"] == "partial"
            assert result["sources"][0]["stale"] is True
            assert result["sources"][0]["fetched_at"] == fetched
            assert any(event["kind"] == "fomc" for event in result["events"])
    finally:
        svc.clear_cache()
