"""Contratos de GET /api/market/candles/{symbol}: shape Finnhub vía Yahoo.

Finnhub free no sirve velas de mercados no-US; el gráfico de la ficha IBEX
depende de este fallback. Los huecos (close null) se descartan en todos los
arrays para mantener la alineación por índice.
"""

import httpx
import pytest
from fastapi import HTTPException

from app.api.routes import market


def _payload():
    return {
        "chart": {
            "result": [
                {
                    "timestamp": [1000, 2000, 3000],
                    "indicators": {
                        "quote": [
                            {
                                "close": [10.0, None, 12.0],
                                "open": [9.5, 11.0, 11.5],
                                "high": [10.5, None, 12.5],
                                "low": [9.0, 10.5, 11.0],
                                "volume": [100, 200, 300],
                            }
                        ]
                    },
                }
            ]
        }
    }


class _Resp:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload


class _Client:
    def __init__(self, resp=None, exc=None):
        self._resp = resp
        self._exc = exc

    def get(self, *args, **kwargs):
        if self._exc:
            raise self._exc
        return self._resp


def test_candles_drop_null_closes_everywhere_aligned():
    out = market._fetch_yahoo_candles(_Client(resp=_Resp(200, _payload())), "SAN.MC", 0, 9999, "1d")
    assert out is not None
    assert out["s"] == "ok"
    assert out["t"] == [1000, 3000]
    assert out["c"] == [10.0, 12.0]
    assert out["o"] == [9.5, 11.5]
    assert out["h"] == [10.5, 12.5]
    assert out["l"] == [9.0, 11.0]
    assert out["v"] == [100.0, 300.0]


def test_candles_null_ohlc_stays_unknown():
    payload = _payload()
    quote = payload["chart"]["result"][0]["indicators"]["quote"][0]
    quote["open"] = [None, None, None]
    out = market._fetch_yahoo_candles(_Client(resp=_Resp(200, payload)), "SAN.MC", 0, 9999, "1d")
    assert out is not None
    assert out["o"] == [None, None]


def test_candles_all_null_returns_none():
    payload = _payload()
    payload["chart"]["result"][0]["indicators"]["quote"][0]["close"] = [None, None, None]
    assert market._fetch_yahoo_candles(_Client(resp=_Resp(200, payload)), "X", 0, 9999, "1d") is None


def test_candles_http_error_is_not_an_empty_series():
    with pytest.raises(market._YahooCandlesUnavailable):
        market._fetch_yahoo_candles(_Client(exc=httpx.ConnectError("down")), "X", 0, 9999, "1d")


def test_route_404_when_no_data(monkeypatch):
    monkeypatch.setattr(market, "_fetch_yahoo_candles", lambda *a: None)
    with pytest.raises(HTTPException) as exc:
        market.market_candles("NOEXISTE", from_ts=0, to_ts=9999)
    assert exc.value.status_code == 404


def test_route_rejects_inverted_range():
    with pytest.raises(HTTPException):
        market.market_candles("SAN.MC", from_ts=9999, to_ts=1000)


def test_route_caches(monkeypatch):
    calls = []

    def fake_fetch(client, symbol, from_ts, to_ts, interval):
        calls.append(symbol)
        return {"s": "ok", "c": [1.0], "t": [1], "o": [1.0], "h": [1.0], "l": [1.0], "v": [0.0]}

    monkeypatch.setattr(market, "_fetch_yahoo_candles", fake_fetch)
    ticker = "CANDLE-CACHE-XYZ"
    market._candles_cache.clear()
    first = market.market_candles(ticker, from_ts=0, to_ts=9999)
    second = market.market_candles(ticker, from_ts=0, to_ts=9999)
    assert first == second
    assert calls == [ticker]


class _RecordingClient:
    def __init__(self, resp):
        self._resp = resp
        self.urls: list[str] = []

    def get(self, url, **kwargs):
        self.urls.append(url)
        return self._resp


def test_candles_request_dashed_symbol_for_share_class():
    # Sin la traduccion BRK.B -> BRK-B, Yahoo da 404 y el historial de la
    # ficha sale vacio (F161: chip «parcial» sin serie que mostrar).
    client = _RecordingClient(_Resp(200, _payload()))
    out = market._fetch_yahoo_candles(client, "BRK.B", 0, 9999, "1d")
    assert out is not None
    assert client.urls == [f"{market._YAHOO_CHART_URL}/BRK-B"]


@pytest.mark.parametrize("shape", ["null", "absent", "short"])
def test_yahoo_close_only_keeps_prices_but_never_fabricates_ohlc(shape):
    payload = _payload()
    quote = payload["chart"]["result"][0]["indicators"]["quote"][0]
    for key in ("open", "high", "low", "volume"):
        if shape == "absent":
            quote.pop(key)
        else:
            quote[key] = [None, None, None] if shape == "null" else [None]
    out = market._fetch_yahoo_candles(_Client(resp=_Resp(200, payload)), "HIMS", 0, 9999, "1d")
    assert out is not None
    assert out["c"] == [10, 12]
    assert out["t"] == [1000, 3000]
    for key in ("o", "h", "l", "v"):
        assert out[key] == [None, None]


def test_optional_ohlc_fields_are_independently_preserved():
    payload = _payload()
    quote = payload["chart"]["result"][0]["indicators"]["quote"][0]
    quote["open"] = [None, None, 11.5]
    quote["high"] = [10.5, None, None]
    quote["low"] = [9, None, float("nan")]
    out = market._fetch_yahoo_candles(_Client(resp=_Resp(200, payload)), "HIMS", 0, 9999, "1d")
    assert out is not None
    assert out["o"] == [None, 11.5]
    assert out["h"] == [10.5, None]
    assert out["l"] == [9, None]


def test_candles_carry_currency_declared_in_same_yahoo_response():
    payload = _payload()
    payload["chart"]["result"][0]["meta"] = {"currency": "GBp"}
    out = market._fetch_yahoo_candles(_Client(resp=_Resp(200, payload)), "CGEO.L", 0, 9999, "1d")
    assert out is not None and out["currency"] == "GBp"


def test_candles_without_meta_currency_have_no_currency_key():
    out = market._fetch_yahoo_candles(_Client(resp=_Resp(200, _payload())), "SAN.MC", 0, 9999, "1d")
    assert out is not None and "currency" not in out


@pytest.mark.parametrize("other_range", [(1, 4000), (0, 4001), (30, 4030)])
def test_candle_cache_buckets_window_but_serves_exact_range(monkeypatch, other_range):
    # La clave exacta en segundos nunca acertaba entre visitas (`to`=ahora):
    # la ventana se agrupa al día para fetchear/cachear y cada respuesta se
    # filtra a su rango exacto, sin velas fuera de [from, to].
    monkeypatch.setattr(market, "_candles_cache", {})
    monkeypatch.setattr(market, "_shared_yahoo_client", lambda: object())
    calls = []

    def fetch(_client, _symbol, start, end, _interval):
        calls.append((start, end))
        stamps = [0, 1000, 2000, 3000, 4000, 5000]
        return {
            "s": "ok",
            "t": stamps,
            "c": [float(s) for s in stamps],
            "o": [None] * len(stamps),
            "h": [None] * len(stamps),
            "l": [None] * len(stamps),
            "v": [None] * len(stamps),
        }

    monkeypatch.setattr(market, "_fetch_yahoo_candles", fetch)
    assert market.market_candles("AAA", from_ts=0, to_ts=4000)["t"] == [0, 1000, 2000, 3000, 4000]
    other = market.market_candles("AAA", from_ts=other_range[0], to_ts=other_range[1])
    assert other["t"] == [s for s in (0, 1000, 2000, 3000, 4000, 5000) if other_range[0] <= s <= other_range[1]]
    assert other["c"] == [float(s) for s in other["t"]]
    assert market.market_candles("AAA", from_ts=0, to_ts=4000)["t"] == [0, 1000, 2000, 3000, 4000]
    # Un solo fetch, con la ventana agrupada al día.
    assert calls == [(0, 86400)]


def test_candle_route_singleflight_concurrent_same_window(monkeypatch):
    # Snapshot + gráfico + reintento a la vez: un solo fetch a Yahoo.
    import threading
    import time as time_module

    monkeypatch.setattr(market, "_candles_cache", {})
    monkeypatch.setattr(market, "_shared_yahoo_client", lambda: object())
    calls = []

    def fetch(_client, _symbol, start, end, _interval):
        calls.append((start, end))
        time_module.sleep(0.05)
        return {"s": "ok", "t": [1000], "c": [1.0], "o": [1.0], "h": [1.0], "l": [1.0], "v": [1.0]}

    monkeypatch.setattr(market, "_fetch_yahoo_candles", fetch)
    results = []
    threads = [
        threading.Thread(
            target=lambda offset=offset: results.append(
                market.market_candles("AAA", from_ts=offset, to_ts=4000 + offset)["t"]
            )
        )
        for offset in (0, 10, 20, 30)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results == [[1000]] * 4
    assert calls == [(0, 86400)]


def test_candle_route_404_when_bucket_has_no_bars_in_exact_window(monkeypatch):
    monkeypatch.setattr(market, "_candles_cache", {})
    monkeypatch.setattr(market, "_shared_yahoo_client", lambda: object())
    monkeypatch.setattr(
        market,
        "_fetch_yahoo_candles",
        lambda *a: {"s": "ok", "t": [5000], "c": [1.0], "o": [1.0], "h": [1.0], "l": [1.0], "v": [1.0]},
    )
    with pytest.raises(HTTPException) as exc:
        market.market_candles("AAA", from_ts=0, to_ts=4000)
    assert exc.value.status_code == 404


@pytest.mark.parametrize("mode,expected,retry_after", [
    ("limited", 503, "60"), ("limited_date", 503, "Wed, 01 Jan 2031 00:00:00 GMT"),
    ("limited_invalid", 503, None), ("bad_gateway", 502, None), ("connection_error", 502, None),
    ("empty", 404, None), ("malformed", 502, None),
    ("reverse", 422, None), ("equal", 422, None),
])
def test_candle_http_distinguishes_provider_failure_from_empty_and_bad_range(monkeypatch, mode, expected, retry_after):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    calls = []

    def yahoo(request):
        calls.append(request)
        match mode:
            case "limited":
                return httpx.Response(429, headers={"Retry-After": "60"})
            case "limited_date":
                return httpx.Response(429, headers={"Retry-After": "Wed, 01 Jan 2031 00:00:00 GMT"})
            case "limited_invalid":
                return httpx.Response(429, headers={"Retry-After": "not an HTTP date"})
            case "bad_gateway":
                return httpx.Response(502, text="internal upstream body")
            case "connection_error":
                raise httpx.ConnectError("internal upstream address")
            case "empty":
                return httpx.Response(200, json={"chart": {"result": [], "error": None}})
            case "malformed":
                return httpx.Response(200, json={"unexpected": "internal upstream body"})
            case _:
                pytest.fail("an invalid range never reaches the upstream")

    params = {"from": 3000 if mode == "reverse" else 1000, "to": 1000 if mode == "equal" else 2000}
    app = FastAPI()
    app.include_router(market.router, prefix="/api/market")
    monkeypatch.setattr(market, "_candles_cache", {})
    with httpx.Client(transport=httpx.MockTransport(yahoo)) as provider:
        monkeypatch.setattr(market, "_shared_yahoo_client", lambda: provider)
        response = TestClient(app).get("/api/market/candles/ACME.L", params=params)
    assert response.status_code == expected
    assert response.headers.get("retry-after") == retry_after
    assert "internal upstream" not in response.text
    # bad_gateway/connection_error prueban query2 antes de rendirse.
    assert len(calls) == (0 if expected == 422 else 2 if mode in ("bad_gateway", "connection_error") else 1)
    assert not market._candles_cache


@pytest.mark.parametrize("mode,status", [
    ("close_string", 502), ("timestamp_string", 502), ("close_mapping", 502),
    ("empty_arrays", 404), ("metadata_only", 404), ("empty_quote_list", 404),
    ("close_only_gbp", 200), ("corrupt_optional_arrays", 200),
])
def test_candle_http_validates_containers_before_iterating(monkeypatch, mode, status):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    result = {"timestamp": [1000, 2000, 3000], "meta": {"currency": "GBp"},
              "indicators": {"quote": [{"close": [10, None, 12]}]}}
    match mode:
        case "close_string":
            result["indicators"]["quote"][0]["close"] = "123"
        case "close_mapping":
            result["indicators"]["quote"][0]["close"] = {"0": 1, "1": 2, "2": 3}
        case "timestamp_string":
            result["timestamp"] = "123"
        case "empty_arrays":
            result["timestamp"] = []
            result["indicators"]["quote"][0]["close"] = []
        case "metadata_only":
            result = {"meta": {"currency": "GBp"}}
        case "empty_quote_list":
            result["timestamp"] = None
            result["indicators"]["quote"] = []
        case "corrupt_optional_arrays":
            result["indicators"]["quote"][0].update(open="123", high="456", low="789", volume="123")
    calls = []

    def yahoo(request):
        calls.append(request)
        return httpx.Response(200, json={"chart": {"result": [result], "error": None}})

    app = FastAPI()
    app.include_router(market.router, prefix="/api/market")
    monkeypatch.setattr(market, "_candles_cache", {})
    with httpx.Client(transport=httpx.MockTransport(yahoo)) as provider:
        monkeypatch.setattr(market, "_shared_yahoo_client", lambda: provider)
        client = TestClient(app)
        for _ in range(2):
            res = client.get("/api/market/candles/ACME.L", params={"from": 0, "to": 4000})
            assert res.status_code == status
            if status == 200:
                data = res.json()
                assert data["t"] == [1000, 3000] and data["c"] == [10, 12]
                assert data["currency"] == "GBp"
                assert all(data[key] == [None, None] for key in ("o", "h", "l", "v"))
    assert len(calls) == (1 if status == 200 else 2)
    assert bool(market._candles_cache) is (status == 200)
