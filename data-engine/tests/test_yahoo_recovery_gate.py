"""Recuperacion Yahoo tras 429: compuerta unica, fallback y banner honesto.

Medido en prod 19-dic-2026 (re-test 6,9: "Yahoo sin recuperar al
reintentar"): getcrumb devolvia 429 cada ~100 ms con el circuito ya
abierto (12->18 fallos en 1 s), las rutas market llamaban a query1 sin
ritmo ni breaker y un 429 sin Retry-After no dejaba cooldown, asi que
cada reintento renovaba el limite por IP.
"""

from __future__ import annotations

import asyncio

import httpx
import pytest

from app.api.routes import market
from app.services.connectors import ca_insider_yahoo, yahoo_gate
from app.services.connectors import yahoo as yahoo_module
from app.services.connectors.global_pacing import GlobalPacer
from app.services.connectors.yahoo import YahooFinanceClient
from app.services.data_source_health import get_data_source_registry


@pytest.fixture()
def pacer(monkeypatch):
    p = GlobalPacer("yahoo-test", min_interval_seconds=0.01, redis_client_factory=None)
    monkeypatch.setattr(yahoo_gate, "yahoo_pacer", p)
    return p


def test_429_sin_retry_after_deja_cooldown_y_pace_sync_corta(pacer):
    yahoo_gate.note_rate_limited(None)
    assert 50 < pacer.blocked_for() <= yahoo_gate.DEFAULT_RATE_LIMIT_COOLDOWN_SECONDS
    with pytest.raises(yahoo_gate.YahooBusy):
        yahoo_gate.pace_sync(1.0)


class _Resp:
    def __init__(self, status, payload=None, headers=None):
        self.status_code = status
        self._payload = payload
        self.headers = headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                str(self.status_code),
                request=httpx.Request("GET", "http://x"),
                response=httpx.Response(self.status_code, headers=self.headers),
            )

    def json(self):
        return self._payload


def _async_client(monkeypatch, handler):
    class _C:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, **k):
            return handler(url)

    async def no_pace(_max_wait):
        return None

    monkeypatch.setattr(yahoo_module, "pace", no_pace)
    monkeypatch.setattr(yahoo_module.httpx, "AsyncClient", _C)


def test_chart_5xx_en_query1_recupera_en_query2_sin_degradar(monkeypatch):
    hosts = []
    payload = {"chart": {"result": [{"meta": {"regularMarketPrice": 10.0}}]}}

    def handler(url):
        hosts.append(url)
        return _Resp(502) if "query1" in url else _Resp(200, payload)

    _async_client(monkeypatch, handler)
    meta = asyncio.run(YahooFinanceClient().quote("AAPL"))
    assert meta["regularMarketPrice"] == 10.0
    assert len(hosts) == 2 and "query2" in hosts[1]
    status = get_data_source_registry().get_status("yahoo_finance")
    assert status.consecutive_failures == 0


def test_chart_429_no_reintenta_en_query2_y_registra_un_fallo(monkeypatch):
    hosts = []

    def handler(url):
        hosts.append(url)
        return _Resp(429)

    _async_client(monkeypatch, handler)
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(YahooFinanceClient().quote("AAPL"))
    assert len(hosts) == 1  # limite por IP: el otro host no ayuda
    status = get_data_source_registry().get_status("yahoo_finance")
    assert status.consecutive_failures == 1


def test_crumb_circuito_abierto_no_llama_ni_infla_fallos():
    registry = get_data_source_registry()
    for _ in range(3):
        registry.record_failure("yahoo_quotesummary", "HTTP 429 al pedir crumb")
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, text="crumb123")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(ca_insider_yahoo.YahooQuoteSummaryCircuitOpen):
        ca_insider_yahoo.yahoo_session(client)
    assert calls == []
    assert registry.get_status("yahoo_quotesummary").consecutive_failures == 3


def test_crumb_429_registra_causa_real_solo_en_su_carril(monkeypatch):
    monkeypatch.setattr(ca_insider_yahoo, "pace_sync", lambda max_wait=1.0: None)
    noted = []
    monkeypatch.setattr(ca_insider_yahoo, "note_rate_limited", noted.append)

    def handler(request):
        if "getcrumb" in str(request.url):
            return httpx.Response(429, text="Too Many Requests")
        return httpx.Response(404, text="")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(RuntimeError, match="yahoo_crumb_unavailable"):
        ca_insider_yahoo.yahoo_session(client)
    registry = get_data_source_registry()
    assert registry.get_status("yahoo_quotesummary").consecutive_failures == 1
    # El banner de precios no degrada por el carril de crumb.
    assert registry.get_status("yahoo_finance").consecutive_failures == 0
    assert registry.aggregate_affected() == []
    assert noted == [None]


def test_velas_5xx_en_query1_recupera_en_query2(monkeypatch):
    monkeypatch.setattr(market, "pace_sync", lambda max_wait=3.0: None)
    hosts = []
    payload = {"chart": {"result": [{
        "timestamp": [1000, 2000],
        "meta": {"currency": "EUR"},
        "indicators": {"quote": [{"close": [10.0, 11.0]}]},
    }], "error": None}}

    def handler(request):
        hosts.append(str(request.url))
        if "query1" in str(request.url):
            return httpx.Response(502, text="bad gateway")
        return httpx.Response(200, json=payload)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    out = market._fetch_yahoo_candles(client, "SAN.MC", 0, 9999, "1d")
    assert out["s"] == "ok" and out["c"] == [10.0, 11.0]
    assert len(hosts) == 2 and "query2" in hosts[1]


def test_velas_429_limitado_con_cooldown_sin_segundo_host(monkeypatch):
    monkeypatch.setattr(market, "pace_sync", lambda max_wait=3.0: None)
    hosts = []

    def handler(request):
        hosts.append(str(request.url))
        return httpx.Response(429, headers={"Retry-After": "60"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(market._YahooCandlesUnavailable) as excinfo:
        market._fetch_yahoo_candles(client, "SAN.MC", 0, 9999, "1d")
    assert excinfo.value.limited is True
    assert excinfo.value.retry_after == "60"
    assert len(hosts) == 1
    assert market.blocked_seconds() > 0
