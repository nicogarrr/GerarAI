"""YahooFinanceClient respeta el circuit breaker de "yahoo_finance" (antes solo informaba)."""

from __future__ import annotations

import asyncio

import pytest

from app.services.connectors import yahoo as yahoo_module
from app.services.connectors.yahoo import REGISTRY_KEY, YahooCircuitOpen, YahooFinanceClient
from app.services.data_source_health import CircuitState, get_data_source_registry


@pytest.fixture()
def status():
    st = get_data_source_registry().get_status(REGISTRY_KEY)
    st.record_success(1.0)
    yield st
    st.record_success(1.0)


class _NoNetwork:
    calls = 0

    def __init__(self, *a, **k):
        type(self).calls += 1
        raise AssertionError("no debe haber llamada de red con el circuito abierto")


def _open(status):
    for _ in range(status.failure_threshold):
        status.record_failure("HTTP 429: rate limit")
    assert status.state == CircuitState.OPEN


def test_circuito_abierto_no_llama_a_yahoo(status, monkeypatch):
    _open(status)
    monkeypatch.setattr(yahoo_module.httpx, "AsyncClient", _NoNetwork)
    _NoNetwork.calls = 0
    with pytest.raises(YahooCircuitOpen):
        asyncio.run(YahooFinanceClient().quote("AAPL"))
    assert _NoNetwork.calls == 0


def test_circuito_abierto_es_runtime_error_que_los_consumidores_ya_tratan(status, monkeypatch):
    _open(status)
    monkeypatch.setattr(yahoo_module.httpx, "AsyncClient", _NoNetwork)
    with pytest.raises(RuntimeError):
        asyncio.run(YahooFinanceClient().extended_chart("AAPL"))


def test_circuito_cerrado_sigue_llamando(status, monkeypatch):
    class _Boom:
        calls = 0

        def __init__(self, *a, **k):
            type(self).calls += 1
            raise yahoo_module.httpx.ConnectError("x")

    monkeypatch.setattr(yahoo_module.httpx, "AsyncClient", _Boom)
    assert status.state == CircuitState.CLOSED
    with pytest.raises(yahoo_module.httpx.ConnectError):
        asyncio.run(YahooFinanceClient().quote("AAPL"))
    assert _Boom.calls == 2  # query1 + respaldo query2 ante fallo de red


def test_tras_el_enfriamiento_se_reintenta(status, monkeypatch):
    _open(status)
    status.last_failure_time -= status.cooldown_seconds + 1

    class _Boom:
        calls = 0

        def __init__(self, *a, **k):
            type(self).calls += 1
            raise yahoo_module.httpx.ConnectError("x")

    monkeypatch.setattr(yahoo_module.httpx, "AsyncClient", _Boom)
    with pytest.raises(yahoo_module.httpx.ConnectError):
        asyncio.run(YahooFinanceClient().quote("AAPL"))
    assert _Boom.calls == 2  # query1 + respaldo query2 ante fallo de red
