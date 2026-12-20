"""Precio BYOK de ficha: Alpaca IEX/SIP y Twelve, solo sesion del tenant."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import httpx
import pytest

from app.services import byok_quote_service as svc
from app.services.extended_quote_service import ExtendedQuote

# 2026-12-18 15:00 UTC = 10:00 ET, sesion regular.
NOW = int(datetime(2026, 12, 18, 15, 0, tzinfo=UTC).timestamp())


@pytest.fixture(autouse=True)
def _clear_private_caches():
    svc._private_cache.clear()
    svc._feed_memo.clear()
    yield
    svc._private_cache.clear()
    svc._feed_memo.clear()


def _keys(monkeypatch, mapping):
    monkeypatch.setattr(
        svc, "resolve_provider_key",
        lambda db, tenant, provider: (mapping.get(provider), "ns"),
    )
    monkeypatch.setattr(
        svc, "stored_api_secret",
        lambda db, tenant, provider: mapping.get("alpaca_secret"),
    )


def _alpaca_payload(price=101.0, ts=NOW - 5):
    iso = datetime.fromtimestamp(ts, UTC).isoformat().replace("+00:00", "Z")
    return {
        "latestTrade": {"p": price, "t": iso},
        "dailyBar": {"o": 99.0, "h": 102.0, "l": 98.0, "c": price},
        "prevDailyBar": {"c": 100.0},
    }


def test_alpaca_sip_403_cae_a_iex_y_cachea_solo_para_ese_tenant(monkeypatch):
    _keys(monkeypatch, {"alpaca": "PK123", "alpaca_secret": "secreto"})
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        assert request.headers["APCA-API-KEY-ID"] == "PK123"
        assert request.headers["APCA-API-SECRET-KEY"] == "secreto"
        if request.url.params.get("feed") == "sip":
            return httpx.Response(403, json={"message": "subscription does not permit"})
        return httpx.Response(200, json=_alpaca_payload())

    transport = httpx.MockTransport(handler)
    quote = asyncio.run(svc.fetch_byok_quote(None, 7, "AAPL", transport=transport))
    assert quote is not None and quote.price == 101.0
    assert quote.source == "Alpaca IEX, una bolsa (tu clave)"
    assert [c.url.params.get("feed") for c in calls] == ["sip", "iex"]
    # Misma sesion/tenant: cache privada, sin segunda llamada ni credito.
    again = asyncio.run(svc.fetch_byok_quote(None, 7, "AAPL", transport=transport))
    assert again == quote and len(calls) == 2
    # Otro tenant NO recibe la copia: llama con su propia clave (y el
    # memo de feed tambien es por tenant: vuelve a probar SIP).
    other = asyncio.run(svc.fetch_byok_quote(None, 8, "AAPL", transport=transport))
    assert other == quote and len(calls) == 4


def test_alpaca_con_plan_sip_declara_sip(monkeypatch):
    _keys(monkeypatch, {"alpaca": "PK123", "alpaca_secret": "secreto"})
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json=_alpaca_payload())
    )
    quote = asyncio.run(svc.fetch_byok_quote(None, 7, "MSFT", transport=transport))
    assert quote is not None
    assert quote.source == "Alpaca SIP consolidado (tu clave)"


def test_twelvedata_quote_sin_alpaca_y_listado_no_us_no_llama(monkeypatch):
    _keys(monkeypatch, {"twelvedata": "td-key"})
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        assert request.headers["Authorization"] == "apikey td-key"
        assert "td-key" not in str(request.url)
        return httpx.Response(200, json={
            "symbol": "AAPL", "currency": "USD", "close": "101.25",
            "open": "99", "high": "102", "low": "98",
            "previous_close": "100", "timestamp": NOW - 3,
        })

    transport = httpx.MockTransport(handler)
    quote = asyncio.run(svc.fetch_byok_quote(None, 7, "AAPL", transport=transport))
    assert quote is not None and quote.price == 101.25
    assert quote.source == "Twelve Data (tu clave)"
    # SAN.MC es otro listado: ni Alpaca ni Twelve US deben resolverlo.
    assert asyncio.run(svc.fetch_byok_quote(None, 7, "SAN.MC", transport=transport)) is None
    assert len(calls) == 1


def test_sin_clave_propia_no_se_llama_a_nadie(monkeypatch):
    _keys(monkeypatch, {})
    transport = httpx.MockTransport(
        lambda request: (_ for _ in ()).throw(AssertionError("no debe llamar"))
    )
    assert asyncio.run(svc.fetch_byok_quote(None, 7, "AAPL", transport=transport)) is None


def _base(**over):
    data = dict(
        ticker="AAPL", status="available", session="regular",
        price_session="regular", price=100.5, timestamp=NOW - 50,
        currency="USD", source="Yahoo Finance (no oficial), retraso posible",
        fetched_at=NOW - 50, trading_date="2026-12-18",
        previous_close=100.0, change=0.5, change_percent=0.5,
        high=101.0, low=99.0, metrics_session="2026-12-18",
    )
    data.update(over)
    return ExtendedQuote(**data)


def test_overlay_solo_si_mas_fresco_y_recalcula_contra_la_misma_base():
    byok = svc.ByokQuote(price=102.0, timestamp=NOW - 5, source="Alpaca IEX, una bolsa (tu clave)")
    out = svc.overlay_byok_quote(_base(), byok, now=NOW)
    assert out.price == 102.0 and out.timestamp == NOW - 5
    assert out.source.startswith("Alpaca IEX")
    assert out.change == pytest.approx(2.0)  # contra cierre anterior 100
    assert out.high == 102.0
    viejo = svc.ByokQuote(price=103.0, timestamp=NOW - 60, source="Alpaca IEX, una bolsa (tu clave)")
    assert svc.overlay_byok_quote(_base(), viejo, now=NOW).price == 100.5


def test_overlay_sin_yahoo_se_presenta_fechado_con_su_fuente():
    base = ExtendedQuote(ticker="AAPL", fetched_at=NOW)
    byok = svc.ByokQuote(
        price=102.0, timestamp=NOW - 5,
        source="Twelve Data (tu clave)", previous_close=100.0,
    )
    out = svc.overlay_byok_quote(base, byok, now=NOW)
    assert out.status == "available" and out.session == "regular"
    assert out.price == 102.0 and out.change == pytest.approx(2.0)
    assert out.source == "Twelve Data (tu clave)"


def test_rotar_o_borrar_la_clave_no_sirve_la_copia_anterior(monkeypatch):
    keys = {"twelvedata": "td-vieja"}
    _keys(monkeypatch, keys)
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.headers["Authorization"])
        return httpx.Response(200, json={
            "symbol": "AAPL", "currency": "USD", "close": "101.25",
            "previous_close": "100", "timestamp": NOW - 3,
        })

    transport = httpx.MockTransport(handler)
    assert asyncio.run(svc.fetch_byok_quote(None, 7, "AAPL", transport=transport)) is not None
    # Clave corregida: no se sirve la copia de la anterior ni se espera
    # a que caduque; se llama con la nueva.
    keys["twelvedata"] = "td-nueva"
    assert asyncio.run(svc.fetch_byok_quote(None, 7, "AAPL", transport=transport)) is not None
    assert calls == ["apikey td-vieja", "apikey td-nueva"]
    # Clave borrada: la copia cacheada deja de servirse al instante.
    keys["twelvedata"] = None
    assert asyncio.run(svc.fetch_byok_quote(None, 7, "AAPL", transport=transport)) is None
    assert len(calls) == 2


def test_dos_pestanas_mismo_tenant_una_sola_llamada(monkeypatch):
    _keys(monkeypatch, {"twelvedata": "td-key"})
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={
            "symbol": "AAPL", "currency": "USD", "close": "101.25",
            "previous_close": "100", "timestamp": NOW - 3,
        })

    transport = httpx.MockTransport(handler)

    async def both():
        return await asyncio.gather(
            svc.fetch_byok_quote(None, 7, "AAPL", transport=transport),
            svc.fetch_byok_quote(None, 7, "AAPL", transport=transport),
        )

    first, second = asyncio.run(both())
    assert first is not None and first == second
    assert len(calls) == 1  # un credito Twelve, no uno por pestana
