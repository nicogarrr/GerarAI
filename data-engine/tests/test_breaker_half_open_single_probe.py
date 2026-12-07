"""HALF_OPEN deja pasar UNA sonda, no todas las llamadas concurrentes."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from app.services.connectors import yahoo as yahoo_module
from app.services.connectors.yahoo import REGISTRY_KEY, YahooFinanceClient
from app.services.data_source_health import CircuitState, DataSourceStatus


def _open_status() -> DataSourceStatus:
    st = DataSourceStatus(name="t", is_primary=True, cooldown_seconds=60.0)
    for _ in range(3):
        st.record_failure("HTTP 429")
    assert st.state == CircuitState.OPEN
    return st


def _past_cooldown(st: DataSourceStatus, seconds: float = 61.0) -> None:
    st.last_failure_time -= seconds


def test_solo_una_sonda_en_half_open():
    st = _open_status()
    assert st.can_attempt() is False
    _past_cooldown(st)
    assert [st.can_attempt() for _ in range(5)] == [True, False, False, False, False]
    assert st.state == CircuitState.HALF_OPEN


def test_la_sonda_que_funciona_cierra_y_libera_a_todos():
    st = _open_status()
    _past_cooldown(st)
    assert st.can_attempt() is True
    st.record_success(5.0)
    assert st.state == CircuitState.CLOSED
    assert all(st.can_attempt() for _ in range(3))


def test_la_sonda_que_falla_reabre_y_exige_otro_enfriamiento():
    st = _open_status()
    _past_cooldown(st)
    assert st.can_attempt() is True
    st.record_failure("HTTP 429")
    assert st.state == CircuitState.OPEN
    assert st.can_attempt() is False
    _past_cooldown(st)
    assert st.can_attempt() is True


def test_sonda_perdida_se_reemplaza_tras_otro_enfriamiento():
    st = _open_status()
    _past_cooldown(st)
    assert st.can_attempt() is True
    assert st.can_attempt() is False
    st.probe_started -= 61.0
    assert st.can_attempt() is True


def test_record_reachable_cierra_half_open_pero_no_borra_racha_en_closed():
    st = _open_status()
    _past_cooldown(st)
    st.can_attempt()
    st.record_reachable()
    assert st.state == CircuitState.CLOSED and st.consecutive_failures == 0
    st.record_failure("HTTP 429")
    st.record_reachable()
    assert st.consecutive_failures == 1


class _Resp:
    status_code = 404

    def raise_for_status(self):
        raise httpx.HTTPStatusError("404", request=httpx.Request("GET", "http://x"), response=httpx.Response(404))


class _Client404:
    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get(self, *a, **k):
        return _Resp()


def test_404_de_yahoo_cierra_la_sonda_half_open(monkeypatch):
    from app.services.data_source_health import get_data_source_registry

    st = get_data_source_registry().get_status(REGISTRY_KEY)
    st.record_success(1.0)
    try:
        for _ in range(st.failure_threshold):
            st.record_failure("HTTP 429")
        _past_cooldown(st, st.cooldown_seconds + 1)
        monkeypatch.setattr(yahoo_module.httpx, "AsyncClient", _Client404)
        with pytest.raises(httpx.HTTPStatusError):
            asyncio.run(YahooFinanceClient().quote("ZZZZ"))
        assert st.state == CircuitState.CLOSED
    finally:
        st.record_success(1.0)
