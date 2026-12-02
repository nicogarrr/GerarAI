"""#6304 (solo tests): single-flight de KeyStatsService._yahoo y AnalystHistoryService.get."""

from __future__ import annotations

import asyncio
import threading
from datetime import date

import pytest

from app.services import analyst_history_service as hist
from app.services import key_stats_service as ks

TODAY = date(2026, 12, 2)


class Harness:
    """Misma superficie para los dos servicios: call(symbol) -> resultado; failed(resultado)."""

    def __init__(self, name, monkeypatch):
        self.name = name
        self.monkeypatch = monkeypatch
        self.calls: list[str] = []
        self.started = threading.Event()
        self.release = threading.Event()
        self.fail = False
        self.service = ks.KeyStatsService() if name == "key_stats" else hist.AnalystHistoryService()
        self.module = ks if name == "key_stats" else hist
        if name == "key_stats":
            monkeypatch.setattr(ks, "_fetch_yahoo_info", self._fetch_info)
            monkeypatch.setattr(ks, "normalize_yahoo_info", lambda info, today: {"low_52w": 1.0, "n": info["n"]})
        else:
            monkeypatch.setattr(hist, "_fetch_sync", self._fetch_hist)

    def _fetch_info(self, symbol):
        self.calls.append(symbol)
        self.started.set()
        assert self.release.wait(3)
        if self.fail:
            raise RuntimeError("yahoo down")
        return {"n": len(self.calls)}

    def _fetch_hist(self, symbol):
        self.calls.append(symbol)
        self.started.set()
        assert self.release.wait(3)
        if self.fail:
            raise RuntimeError("yahoo down")
        return {"quote_type": "ETF", "currency": "USD"}

    def call(self, symbol):
        if self.name == "key_stats":
            return self.service._yahoo(symbol, TODAY)
        return self.service.get(symbol, today=TODAY)

    @staticmethod
    def _norm(symbol):
        return symbol

    def failed(self, result) -> bool:
        return result is None if self.name == "key_stats" else result.note_code == "fetch_failed"

    def ok(self, result) -> bool:
        return isinstance(result, dict) if self.name == "key_stats" else result.note_code == "not_equity"

    def set_timeout(self, seconds):
        self.monkeypatch.setattr(self.module, "FETCH_TIMEOUT_SECONDS", seconds)

    @property
    def inflight(self):
        return self.service._inflight


@pytest.fixture(params=["key_stats", "analyst_history"])
def h(request, monkeypatch):
    return Harness(request.param, monkeypatch)


def test_concurrent_calls_for_one_symbol_make_one_request(h):
    async def run():
        tasks = [asyncio.create_task(h.call("SFA")) for _ in range(6)]
        assert await asyncio.to_thread(h.started.wait, 2)
        await asyncio.sleep(0.05)
        assert (asyncio.get_running_loop(), "SFA") in h.inflight
        assert len(h.inflight) == 1
        h.release.set()
        results = await asyncio.gather(*tasks)
        assert all(h.ok(r) for r in results)
        assert h.inflight == {}

    asyncio.run(run())
    assert h.calls == ["SFA"]


def test_different_symbols_are_not_merged(h):
    async def run():
        tasks = [asyncio.create_task(h.call(s)) for s in ("AAA", "BBB")]
        await asyncio.sleep(0.05)
        assert {k[1] for k in h.inflight} == {"AAA", "BBB"}
        h.release.set()
        assert all(h.ok(r) for r in await asyncio.gather(*tasks))

    asyncio.run(run())
    assert sorted(h.calls) == ["AAA", "BBB"]


def test_cancelling_one_caller_does_not_cancel_the_shared_fetch(h):
    async def run():
        first = asyncio.create_task(h.call("CXL"))
        assert await asyncio.to_thread(h.started.wait, 2)
        second = asyncio.create_task(h.call("CXL"))
        await asyncio.sleep(0.02)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        shared = h.inflight[(asyncio.get_running_loop(), "CXL")]
        assert not shared.cancelled() and not shared.done()
        h.release.set()
        assert h.ok(await second)

    asyncio.run(run())
    assert h.calls == ["CXL"]


def test_a_caller_timeout_does_not_cancel_the_fetch_other_callers_wait_for(h):
    async def run():
        h.set_timeout(0.05)
        late = asyncio.create_task(h.call("TMO"))
        assert await asyncio.to_thread(h.started.wait, 2)
        # El que llega primero agota su espera: se declara fallo sin romper a nadie.
        assert h.failed(await late)
        if h.name == "analyst_history":
            shared = h.inflight[(asyncio.get_running_loop(), "TMO")]
            assert not shared.cancelled() and not shared.done()
            h.set_timeout(3)
            joiner = asyncio.create_task(h.call("TMO"))
            await asyncio.sleep(0.02)
            h.release.set()
            assert h.ok(await joiner)
        else:
            h.release.set()
        await asyncio.sleep(0.05)
        assert h.inflight == {}

    asyncio.run(run())
    assert h.calls == ["TMO"]


def test_failure_cleans_inflight_and_the_next_call_retries(h):
    h.fail = True

    async def run():
        task = asyncio.create_task(h.call("BAD"))
        assert await asyncio.to_thread(h.started.wait, 2)
        h.release.set()
        assert h.failed(await task)
        await asyncio.sleep(0)
        assert h.inflight == {}
        # Un fallo nunca se cachea ni se reutiliza: el siguiente intento vuelve a pedir.
        h.fail = False
        assert h.ok(await h.call("BAD"))
        assert h.inflight == {}

    asyncio.run(run())
    assert h.calls == ["BAD", "BAD"]


def test_success_cleans_inflight(h):
    h.release.set()

    async def run():
        assert h.ok(await h.call("OKK"))
        await asyncio.sleep(0)
        assert h.inflight == {}

    asyncio.run(run())


def test_flights_are_keyed_by_event_loop_so_separate_loops_never_share_a_task(h):
    h.fail = True
    h.release.set()
    keys: list = []

    async def run():
        task = asyncio.create_task(h.call("LOOP"))
        await asyncio.sleep(0)
        keys.extend(h.inflight)
        assert h.failed(await task)

    asyncio.run(run())
    asyncio.run(run())
    assert h.calls == ["LOOP", "LOOP"]
    assert len(keys) == 2
    assert keys[0][0] is not keys[1][0]
    assert all(k[1] == "LOOP" for k in keys)
    assert h.inflight == {}


def test_history_normalises_the_symbol_for_the_flight_key(monkeypatch):
    h = Harness("analyst_history", monkeypatch)

    async def run():
        tasks = [asyncio.create_task(h.call(s)) for s in ("asts", " ASTS ", "AstS")]
        assert await asyncio.to_thread(h.started.wait, 2)
        await asyncio.sleep(0.05)
        assert {k[1] for k in h.inflight} == {"ASTS"}
        h.release.set()
        await asyncio.gather(*tasks)

    asyncio.run(run())
    assert h.calls == ["ASTS"]
