"""Mercado cripto (Kraken ranking + Coinbase contraste): fixtures REALES capturados el 2026-12-10."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app.services import cripto_market_service as svc
from app.services.connectors import cripto_spot as conn
from app.services.connectors.base import DEFAULT_MAX_RETRIES
from app.services.connectors.cripto_spot import (
    CriptoSpotClient,
    CriptoSpotError,
    parse_coinbase_stats,
    parse_kraken,
)
from app.services.data_source_health import get_data_source_registry

FX = Path(__file__).parent / "fixtures" / "cripto_mercado_2026_12_10"
T0 = datetime(2026, 12, 10, 0, 0, tzinfo=UTC)
T0_ISO = "2026-12-10T00:00:00+00:00"


@pytest.fixture(autouse=True)
def _limpia_cache():
    svc.clear_cache()
    yield
    svc.clear_cache()


def load(name: str):
    return json.loads((FX / name).read_text(encoding="utf-8"))


def handler_ok(request: httpx.Request) -> httpx.Response:
    if request.url.host == "api.kraken.com":
        return httpx.Response(200, json=load("kraken_ticker.json"))
    product = request.url.path.split("/")[2].removesuffix("-USD")
    return httpx.Response(200, json=load("coinbase_stats.json")[product])


def _client(handler=handler_ok) -> CriptoSpotClient:
    return CriptoSpotClient(httpx.AsyncClient(transport=httpx.MockTransport(handler)), now=lambda: T0)


def test_parse_kraken_fixture_real_claves_legacy_y_volumen_inferido():
    q = parse_kraken(load("kraken_ticker.json"))
    # Medido 2026-12-10: XBTUSD llega como XXBTZUSD y DOGEUSD como XDGUSD.
    assert set(q) == {"BTC", "ETH", "SOL", "XRP", "DOGE", "ADA", "AVAX", "LINK"}
    assert q["BTC"].precio == 50266.2
    assert q["BTC"].volumen_usd_24h == pytest.approx(427787296.53, rel=1e-9)
    assert q["DOGE"].precio == 0.0490917
    # BNBUSD viene en la respuesta pero no esta en el universo: se ignora.
    assert "BNB" not in q


def test_parse_kraken_error_con_http_200_es_fallo():
    with pytest.raises(CriptoSpotError):
        parse_kraken({"error": ["EGeneral:Too many requests"], "result": {}})
    with pytest.raises(CriptoSpotError):
        parse_kraken({"error": [], "result": "x"})
    with pytest.raises(CriptoSpotError):
        parse_kraken([1])


def test_parse_kraken_precio_no_numerico_o_cero_es_error_no_cifra():
    row = {"c": ["x", "1"], "v": ["1", "2"], "p": ["1", "2"]}
    with pytest.raises(CriptoSpotError):
        parse_kraken({"error": [], "result": {"SOLUSD": row}})
    row = {"c": ["10", "1"], "v": ["1", "0"], "p": ["1", "2"]}
    with pytest.raises(CriptoSpotError):
        parse_kraken({"error": [], "result": {"SOLUSD": row}})
    with pytest.raises(CriptoSpotError):
        parse_kraken({"error": [], "result": {"SOLUSD": {"c": ["10"]}}})


def test_parse_coinbase_stats_fixture_real():
    assert parse_coinbase_stats(load("coinbase_stats.json")["BTC"]) == 50271.47
    with pytest.raises(CriptoSpotError):
        parse_coinbase_stats({"last": "NaN"})
    with pytest.raises(CriptoSpotError):
        parse_coinbase_stats({})
    with pytest.raises(CriptoSpotError):
        parse_coinbase_stats([])


def test_conector_pide_los_8_pares_y_user_agent_sin_arroba():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["user-agent"] == "GerarAI-macro/1.0"
        assert "@" not in request.headers["user-agent"]
        seen.append(request.url)
        return handler_ok(request)

    asyncio.run(_client(handler).kraken())
    assert dict(seen[0].params) == {"pair": "XBTUSD,ETHUSD,SOLUSD,XRPUSD,DOGEUSD,ADAUSD,AVAXUSD,LINKUSD"}


def test_ranking_por_volumen_usd_de_kraken():
    out = asyncio.run(svc.get_market(_client(), now=lambda: T0))
    # Medido 2026-12-10: LINK (5,28 M$) supera a DOGE (5,11 M$).
    assert [i["simbolo"] for i in out["items"]] == [
        "BTC", "ETH", "SOL", "XRP", "LINK", "DOGE", "ADA", "AVAX",
    ]
    assert [i["rank"] for i in out["items"]] == [1, 2, 3, 4, 5, 6, 7, 8]
    btc = out["items"][0]
    assert btc["precio_usd"] == 50266.2 and btc["precio_procedencia"] == "OFICIAL"
    assert btc["volumen_procedencia"] == "INFERIDO"
    # Variacion hoy: ultimo (50266.2) vs apertura Kraken "o" (47293.8).
    assert btc["variacion_pct"] == 6.285 and btc["variacion_procedencia"] == "INFERIDO"
    assert btc["precio_contraste_usd"] == 50271.47
    assert btc["divergencia_pct"] == 0.01 and btc["aviso"] is None
    assert out["status"] == "ok" and out["fuente"] == "Kraken" and out["contraste"] == "Coinbase Exchange"
    assert out["leido"] == T0_ISO
    assert "coingecko" not in json.dumps(out).lower()


def test_divergencia_en_el_borde_del_1_por_ciento():
    q = parse_kraken(load("kraken_ticker.json"))
    items = svc.build_items(q, {"BTC": 50266.2 * 1.0101})
    btc = next(i for i in items if i["simbolo"] == "BTC")
    assert btc["divergencia_pct"] == 1.01 and "difieren un 1.01 %" in btc["aviso"]
    items = svc.build_items(q, {"BTC": 50266.2 * 0.9899})
    assert "difieren un 1.01 %" in next(i for i in items if i["simbolo"] == "BTC")["aviso"]
    items = svc.build_items(q, {"BTC": 50266.2 * 1.0099})
    assert next(i for i in items if i["simbolo"] == "BTC")["aviso"] is None
    assert svc.DIVERGENCIA_AVISO_PCT == 1.0


def test_moneda_ausente_en_kraken_va_al_final_sin_cifra():
    q = parse_kraken(load("kraken_ticker.json"))
    del q["ETH"]
    items = svc.build_items(q, None)
    assert items[-1]["simbolo"] == "ETH" and items[-1]["estado"] == "sin_datos"
    assert items[-1]["precio_usd"] is None and items[-1]["rank"] is None
    assert items[-1]["precio_procedencia"] == "SIN_DATOS"
    assert [i["rank"] for i in items[:-1]] == [1, 2, 3, 4, 5, 6, 7]


def test_coinbase_caido_mantiene_ranking_y_avisa():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.kraken.com":
            return handler_ok(request)
        return httpx.Response(500, text="down")

    out = asyncio.run(svc.get_market(_client(handler), now=lambda: T0))
    assert out["status"] == "partial" and "Coinbase no responde" in out["aviso"]
    assert out["items"][0]["precio_contraste_usd"] is None and out["items"][0]["rank"] == 1


def test_coinbase_parcial_avisa_y_sale_partial():
    """Coinbase devuelve 7 de 8: la fila va sin contraste Y el status global es partial con aviso."""
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.kraken.com":
            return handler_ok(request)
        product = request.url.path.split("/")[2].removesuffix("-USD")
        if product == "AVAX":
            return httpx.Response(500, text="down")
        return httpx.Response(200, json=load("coinbase_stats.json")[product])

    out = asyncio.run(svc.get_market(_client(handler), now=lambda: T0))
    assert out["status"] == "partial"
    assert "Coinbase no devuelve contraste para AVAX" in out["aviso"]
    avax = next(i for i in out["items"] if i["simbolo"] == "AVAX")
    assert avax["estado"] == "ok" and avax["precio_contraste_usd"] is None
    # el resto conserva su contraste
    btc = next(i for i in out["items"] if i["simbolo"] == "BTC")
    assert btc["precio_contraste_usd"] == 50271.47


def test_kraken_caido_sin_cache_es_no_disponible_sin_cifras():
    out = asyncio.run(svc.get_market(_client(lambda r: httpx.Response(500, text="down")), now=lambda: T0))
    assert out["status"] == "unavailable" and out["items"] == [] and out["leido"] is None
    assert "Kraken no responde" in out["aviso"]


def test_cache_60s_y_dato_desfasado_a_los_2_intervalos():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return handler_ok(request)

    asyncio.run(svc.get_market(_client(handler), now=lambda: T0))
    primeras = calls["n"]
    asyncio.run(svc.get_market(_client(handler), now=lambda: T0 + timedelta(seconds=59)))
    assert calls["n"] == primeras  # dentro del TTL: sin peticiones nuevas
    assert (svc.CACHE_TTL_SECONDS, svc.MAX_AGE_SECONDS) == (60, 120)
    # Kraken cae: a 120 s se sirve lo leido PERO con aviso visible de fuente
    # caida (antes se servia en silencio como "ok"); a 121 s desfasado, sin cifra.
    caido = _client(lambda r: httpx.Response(500, text="down"))
    out = asyncio.run(svc.get_market(caido, now=lambda: T0 + timedelta(seconds=120)))
    assert out["status"] == "partial" and out["items"][0]["precio_usd"] == 50266.2
    assert out["fuente_caida"] is True and "Kraken no responde" in out["aviso"]
    out = asyncio.run(svc.get_market(caido, now=lambda: T0 + timedelta(seconds=121)))
    assert out["status"] == "partial" and out["items"] == [] and "desfasado" in out["aviso"]
    assert out["leido"] == T0_ISO and out["fuente_caida"] is True


def test_antiestampida_50_concurrentes_comparten_una_lectura():
    calls = {"kraken": 0, "coinbase": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["kraken" if request.url.host == "api.kraken.com" else "coinbase"] += 1
        return handler_ok(request)

    async def rafaga():
        return await asyncio.gather(*[svc.get_market(_client(handler), now=lambda: T0) for _ in range(50)])

    outs = asyncio.run(rafaga())
    assert all(o["status"] == "ok" for o in outs)
    assert (calls["kraken"], calls["coinbase"]) == (1, 8)


def test_antiestampida_con_kraken_caido_un_solo_intento_compartido():
    get_data_source_registry().get_status(conn.KRAKEN_KEY).record_success(1.0)
    calls = {"n": 0}

    def caido(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(500, text="down")

    async def rafaga():
        return await asyncio.gather(*[svc.get_market(_client(caido), now=lambda: T0) for _ in range(20)])

    outs = asyncio.run(rafaga())
    assert all(o["status"] == "unavailable" and o["fuente_caida"] is True for o in outs)
    assert calls["n"] == 1 + DEFAULT_MAX_RETRIES


def test_cache_negativa_tras_fallo_no_martillea_la_fuente():
    get_data_source_registry().get_status(conn.KRAKEN_KEY).record_success(1.0)
    calls = {"n": 0}

    def caido(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(500, text="down")

    cliente = _client(caido)
    out = asyncio.run(svc.get_market(cliente, now=lambda: T0))
    assert out["status"] == "unavailable" and out["fuente_caida"] is True
    primeros = calls["n"]
    assert primeros == 1 + DEFAULT_MAX_RETRIES  # reintentos con backoff, una vez
    # Dentro de la cache negativa declarada: ni un solo intento nuevo.
    out = asyncio.run(
        svc.get_market(cliente, now=lambda: T0 + timedelta(seconds=svc.NEGATIVE_TTL_SECONDS - 1))
    )
    assert out["status"] == "unavailable" and calls["n"] == primeros
    # Pasada la cache negativa: se vuelve a intentar.
    out = asyncio.run(
        svc.get_market(cliente, now=lambda: T0 + timedelta(seconds=svc.NEGATIVE_TTL_SECONDS + 1))
    )
    assert out["status"] == "unavailable" and calls["n"] > primeros
    assert svc.NEGATIVE_TTL_SECONDS == 15


def test_fuente_caida_con_cache_avisa_y_sirve_la_ultima_lectura():
    asyncio.run(svc.get_market(_client(), now=lambda: T0))
    caido = _client(lambda r: httpx.Response(500, text="down"))
    # Dentro del TTL (59 s) ni se reintenta ni se avisa: el dato es fresco.
    out = asyncio.run(svc.get_market(caido, now=lambda: T0 + timedelta(seconds=59)))
    assert out["status"] == "ok" and out["fuente_caida"] is False and out["aviso"] is None
    # Caducada la cache (70 s) y Kraken caido: ultima lectura servida con aviso visible.
    out = asyncio.run(svc.get_market(caido, now=lambda: T0 + timedelta(seconds=70)))
    assert out["status"] == "partial" and out["fuente_caida"] is True
    assert "última lectura de las 00:00:00 UTC" in out["aviso"]
    assert out["items"][0]["precio_usd"] == 50266.2 and out["leido"] == T0_ISO


def test_registro_exito_y_fallo_de_cada_fuente():
    reg = get_data_source_registry()
    reg.get_status(conn.KRAKEN_KEY).record_failure("fallo previo de prueba")
    reg.get_status(conn.COINBASE_KEY).record_failure("fallo previo de prueba")
    asyncio.run(svc.get_market(_client(), now=lambda: T0))
    assert reg.get_status(conn.KRAKEN_KEY).consecutive_failures == 0
    assert reg.get_status(conn.COINBASE_KEY).consecutive_failures == 0
    before = reg.get_status(conn.KRAKEN_KEY).consecutive_failures
    with pytest.raises(CriptoSpotError):
        asyncio.run(_client(lambda r: httpx.Response(500, text="down")).kraken())
    assert reg.get_status(conn.KRAKEN_KEY).consecutive_failures == before + 1
    reg.get_status(conn.KRAKEN_KEY).record_success(1.0)
    with pytest.raises(CriptoSpotError):
        asyncio.run(_client(lambda r: httpx.Response(200, text="<html>")).kraken())
    assert reg.get_status(conn.KRAKEN_KEY).consecutive_failures == 1
    reg.get_status(conn.KRAKEN_KEY).record_success(1.0)
    with pytest.raises(CriptoSpotError):
        asyncio.run(_client(lambda r: httpx.Response(200, json={"error": ["x"], "result": {}})).kraken())
    assert reg.get_status(conn.KRAKEN_KEY).consecutive_failures == 1
    reg.get_status(conn.KRAKEN_KEY).record_success(1.0)
    reg.get_status(conn.COINBASE_KEY).record_success(1.0)
    with pytest.raises(CriptoSpotError):
        asyncio.run(_client(lambda r: httpx.Response(500, text="down")).coinbase())
    assert reg.get_status(conn.COINBASE_KEY).consecutive_failures == 1
    reg.get_status(conn.COINBASE_KEY).record_success(1.0)


def _db(tenant):
    return SimpleNamespace(info={"tenant_id": tenant})


def test_ruta_mercado_tenant_de_nico_devuelve_el_resultado_del_servicio(monkeypatch):
    from app.api.routes.cripto import cripto_mercado

    async def fake(*_a, **_k):
        return {"status": "ok", "items": []}

    monkeypatch.setattr(svc, "get_market", fake)
    assert asyncio.run(cripto_mercado(_db(2))) == {"status": "ok", "items": []}


@pytest.mark.parametrize("tenant", [1, 3, 0, None, True, "2"])
def test_ruta_mercado_cerrada_a_otros_tenants_sin_flag(monkeypatch, tenant):
    from app.api.routes.cripto import cripto_mercado

    async def boom(*_a, **_k):
        raise AssertionError("no debe leer Kraken para un tenant no autorizado")

    monkeypatch.setattr(svc, "get_market", boom)
    out = asyncio.run(cripto_mercado(_db(tenant)))
    assert out["status"] == "restricted" and out["items"] == [] and out["leido"] is None
    assert "uso personal" in out["aviso"]


def test_flag_open_to_all_abre_el_mercado_y_por_defecto_esta_cerrado(monkeypatch):
    from app.api.routes.cripto import cripto_mercado
    from app.core.config import Settings

    assert Settings.model_fields["cripto_market_open_to_all"].default is False
    assert svc.market_allowed(2) is True and svc.market_allowed(1) is False

    async def fake(*_a, **_k):
        return {"status": "ok", "items": []}

    monkeypatch.setattr(svc, "get_market", fake)
    monkeypatch.setattr(svc, "get_settings", lambda: SimpleNamespace(cripto_market_open_to_all=True))
    assert asyncio.run(cripto_mercado(_db(1)))["status"] == "ok"


def test_ruta_mercado_por_http_sin_tenant_autorizado_devuelve_restricted(monkeypatch):
    from main import app

    async def boom(*_a, **_k):
        raise AssertionError("no debe leer Kraken")

    monkeypatch.setattr(svc, "get_market", boom)
    r = TestClient(app).get("/api/cripto/mercado")
    assert r.status_code == 200 and r.json()["status"] == "restricted" and r.json()["items"] == []


def test_source_row_lista_para_el_registro_unico():
    out = asyncio.run(svc.get_market(_client(), now=lambda: T0))
    row = svc.source_row(out)
    assert row["id"] == "kraken_market" and row["fuente"] == "Kraken"
    assert row["periodo"] == T0_ISO and row["estado"] == "ok"
    assert "Uso propio" in row["licencia"] and "coinbase.com/legal/market_data" in row["licencia"]


def test_plazo_de_refresco_sirve_copia_fechada_y_no_cuelga(monkeypatch):
    monkeypatch.setattr(svc, "REFRESH_WAIT_SECONDS", 0.05)
    asyncio.run(svc.get_market(_client(), now=lambda: T0))

    class Lento:
        async def kraken(self):
            await asyncio.sleep(0.5)
            raise conn.CriptoSpotError("tarde")

        async def coinbase(self):  # pragma: no cover - no se llega si Kraken falla
            return {}

    async def escenario():
        out = await svc.get_market(Lento(), now=lambda: T0 + timedelta(seconds=70))
        # Copia fechada servida dentro del plazo, etiquetada actualizando.
        assert out["status"] == "partial" and out["actualizando"] is True
        assert out["leido"] == T0_ISO and out["items"][0]["precio_usd"] == 50266.2
        assert "mientras se actualiza" in out["aviso"]
        await svc._inflight  # el refresco sigue en vuelo y anota el fallo
        out = await svc.get_market(Lento(), now=lambda: T0 + timedelta(seconds=71))
        assert out["fuente_caida"] is True and out["actualizando"] is False

    asyncio.run(escenario())


def test_plazo_de_refresco_sin_cache_es_vacio_honesto(monkeypatch):
    monkeypatch.setattr(svc, "REFRESH_WAIT_SECONDS", 0.05)

    class Lento:
        async def kraken(self):
            await asyncio.sleep(0.2)
            return {}, T0

        async def coinbase(self):
            return {}

    async def escenario():
        out = await svc.get_market(Lento(), now=lambda: T0)
        assert out["status"] == "unavailable" and out["items"] == []
        assert out["actualizando"] is True and "reintenta" in out["aviso"]
        await svc._inflight

    asyncio.run(escenario())
