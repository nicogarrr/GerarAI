"""Derivados cripto (velas Kraken, funding/OI OKX): fixtures REALES capturados el 2026-12-10."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from app.services.connectors import cripto_derivados as der
from app.services.connectors import cripto_spot as spot
from app.services.connectors.base import DEFAULT_MAX_RETRIES, UpstreamRateLimited
from app.services.connectors.cripto_spot import CriptoSpotError
from app.services.data_source_health import get_data_source_registry

FX = Path(__file__).parent / "fixtures" / "cripto_derivados_2026_12_10"
T0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)  # >= 04:00: las 3 velas del fixture van CERRADAS
COINS = {c.simbolo: c for c in spot.UNIVERSE}


def load(name: str):
    return json.loads((FX / name).read_text(encoding="utf-8"))


def handler_ok(request: httpx.Request) -> httpx.Response:
    if request.url.host == "api.kraken.com":
        pair = request.url.params["pair"]
        simbolo = next(s for s, c in COINS.items() if c.kraken_pair == pair)
        return httpx.Response(200, json=load("kraken_ohlc.json")[simbolo])
    inst = request.url.params["instId"]
    if "funding-rate" in request.url.path:
        return httpx.Response(200, json=load("okx_funding.json")[inst])
    return httpx.Response(200, json=load("okx_open_interest.json")[inst])


def _client(handler=handler_ok) -> der.CriptoDerivadosClient:
    return der.CriptoDerivadosClient(httpx.AsyncClient(transport=httpx.MockTransport(handler)), now=lambda: T0)


def test_parse_ohlc_fixture_real_velas_exactas():
    velas = der.parse_kraken_ohlc(load("kraken_ohlc.json")["BTC"], COINS["BTC"], now=T0)
    assert len(velas) == 3
    v = velas[0]
    assert v.simbolo == "BTC" and v.ts == datetime.fromtimestamp(1796864400, UTC)
    assert (v.apertura, v.maximo, v.minimo, v.cierre) == (49716.5, 49838.8, 48733.6, 48864.1)
    assert v.volumen == 367.94585202
    assert [v.ts for v in velas] == sorted(v.ts for v in velas)


def test_parse_ohlc_error_con_http_200_es_fallo():
    with pytest.raises(CriptoSpotError):
        der.parse_kraken_ohlc({"error": ["EQuery:Unknown asset pair"], "result": {}}, COINS["BTC"], now=T0)


def test_parse_ohlc_precio_no_numerico_o_cero_es_error():
    fila = [1796864400, "cero", "49838.8", "48733.6", "48864.1", "49191.1", "1.0", 7]
    with pytest.raises(CriptoSpotError):
        der.parse_kraken_ohlc({"error": [], "result": {"XXBTZUSD": [fila]}}, COINS["BTC"], now=T0)
    fila[1] = "0"
    with pytest.raises(CriptoSpotError):
        der.parse_kraken_ohlc({"error": [], "result": {"XXBTZUSD": [fila]}}, COINS["BTC"], now=T0)


def test_parse_ohlc_volumen_cero_es_valido_y_clave_last_no_es_vela():
    fila = [1796864400, "49716.5", "49838.8", "48733.6", "48864.1", "49191.1", "0", 0]
    payload = {"error": [], "result": {"XXBTZUSD": [fila], "last": 1796868000}}
    velas = der.parse_kraken_ohlc(payload, COINS["BTC"], now=T0)
    assert len(velas) == 1 and velas[0].volumen == 0


def test_parse_ohlc_descarta_la_vela_en_formacion():
    """D2: la ultima vela de Kraken viene ABIERTA; no alimenta indicadores (spec).

    Medido en vivo 2026-12-10 11:48 UTC: Kraken devolvia 721 velas con la de
    las 11:00 aun en formacion."""
    cerrada = [1796864400, "49716.5", "49838.8", "48733.6", "48864.1", "49191.1", "1.0", 7]  # 01:00 UTC
    abierta = [1796871600, "50000.0", "50010.0", "49990.0", "50005.0", "50001.0", "0.5", 3]  # 03:00 UTC
    payload = {"error": [], "result": {"XXBTZUSD": [cerrada, abierta], "last": 1796871600}}
    ahora = datetime.fromtimestamp(1796871600 + 40 * 60, UTC)  # 03:40: la de las 03:00 sigue abierta
    velas = der.parse_kraken_ohlc(payload, COINS["BTC"], now=ahora)
    assert [v.ts for v in velas] == [datetime.fromtimestamp(1796864400, UTC)]
    # en el borde exacto de cierre (04:00:00) la vela ya cuenta como cerrada:
    velas2 = der.parse_kraken_ohlc(payload, COINS["BTC"], now=datetime.fromtimestamp(1796875200, UTC))
    assert len(velas2) == 2


def test_parse_funding_fixture_real_tasa_negativa_y_proxima_vacia():
    f = der.parse_okx_funding(load("okx_funding.json")["BTC-USDT-SWAP"], "BTC", T0)
    assert f.simbolo == "BTC" and f.tasa == -0.0000336664599349  # medido: negativa
    assert f.proxima_tasa is None  # nextFundingRate llego "" en la captura real
    assert f.ts_funding == datetime.fromtimestamp(1796889600000 / 1000, UTC)
    assert f.ts_dato == datetime.fromtimestamp(1796874080643 / 1000, UTC) and f.leido == T0


def test_parse_funding_tasa_cero_es_valida():
    row = dict(load("okx_funding.json")["BTC-USDT-SWAP"]["data"][0])
    row["fundingRate"] = "0"
    f = der.parse_okx_funding({"code": "0", "data": [row]}, "BTC", T0)
    assert f.tasa == 0 and f.proxima_tasa is None


def test_parse_okx_code_distinto_de_cero_o_sin_data_es_fallo():
    with pytest.raises(CriptoSpotError):
        der.parse_okx_funding({"code": "50011", "msg": "Too many requests", "data": []}, "BTC", T0)
    with pytest.raises(CriptoSpotError):
        der.parse_okx_oi({"code": "0", "data": []}, "BTC", T0)
    with pytest.raises(CriptoSpotError):
        der.parse_okx_funding({"code": "0", "data": [{"instId": "ETH-USDT-SWAP"}]}, "BTC", T0)


def test_parse_okx_inst_id_de_otra_moneda_con_fila_completa_es_fallo():
    """M1: una fila COMPLETA de otro instId nunca se sirve como la moneda pedida.

    La fila degenerada anterior moria en la guarda numerica; esta muere solo
    si la guarda de instId existe (veracidad: funding de ETH no es de BTC)."""
    row_funding = {
        "instId": "ETH-USDT-SWAP", "fundingRate": "0.001", "nextFundingRate": "0.0005",
        "fundingTime": "1796870400000", "ts": "1796870400000",
    }
    with pytest.raises(CriptoSpotError):
        der.parse_okx_funding({"code": "0", "data": [row_funding]}, "BTC", T0)
    row_oi = {
        "instId": "ETH-USDT-SWAP", "oi": "1000", "oiUsd": "3500000", "ts": "1796870400000",
    }
    with pytest.raises(CriptoSpotError):
        der.parse_okx_oi({"code": "0", "data": [row_oi]}, "BTC", T0)


def test_parse_oi_fixture_real_valores_exactos():
    o = der.parse_okx_oi(load("okx_open_interest.json")["BTC-USDT-SWAP"], "BTC", T0)
    assert o.contratos == 3143959.27000001062
    assert o.usd == 1540294813.47694520297164
    assert o.ts_dato == datetime.fromtimestamp(1796874100785 / 1000, UTC) and o.leido == T0


def test_parse_oi_no_positivo_es_fallo():
    row = dict(load("okx_open_interest.json")["BTC-USDT-SWAP"]["data"][0])
    row["oiUsd"] = "0"
    with pytest.raises(CriptoSpotError):
        der.parse_okx_oi({"code": "0", "data": [row]}, "BTC", T0)


def test_universo_tiene_perpetuo_okx_para_las_8_monedas():
    assert sorted(der.okx_inst(s) for s in COINS) == sorted(
        f"{s}-USDT-SWAP" for s in ("BTC", "ETH", "SOL", "XRP", "DOGE", "ADA", "AVAX", "LINK")
    )
    assert der.INTERVALO_VELA_MINUTOS == 60


def test_cliente_pide_los_endpoints_y_cabeceras_correctas():
    vistos = []

    def handler(request: httpx.Request) -> httpx.Response:
        vistos.append((request.url.host, request.url.path, str(request.url.params), request.headers["user-agent"]))
        return handler_ok(request)

    cliente = _client(handler)
    velas, _ = asyncio.run(cliente.candles(COINS["BTC"]))
    f = asyncio.run(cliente.funding(COINS["ETH"]))
    o = asyncio.run(cliente.open_interest(COINS["DOGE"]))
    assert len(velas) == 3 and f.simbolo == "ETH" and o.simbolo == "DOGE"
    assert vistos[0][1] == "/0/public/OHLC" and "pair=XBTUSD" in vistos[0][2] and "interval=60" in vistos[0][2]
    assert vistos[1][1] == "/api/v5/public/funding-rate" and "instId=ETH-USDT-SWAP" in vistos[1][2]
    assert vistos[2][1] == "/api/v5/public/open-interest" and "instId=DOGE-USDT-SWAP" in vistos[2][2]
    assert all("@" not in ua for *_, ua in vistos)


def test_registro_exito_y_fallo_de_cada_fuente():
    reg = get_data_source_registry()
    reg.get_status(spot.KRAKEN_KEY).record_failure("fallo previo de prueba")
    reg.get_status(der.OKX_KEY).record_failure("fallo previo de prueba")
    asyncio.run(_client().candles(COINS["BTC"]))
    assert reg.get_status(spot.KRAKEN_KEY).consecutive_failures == 0
    asyncio.run(_client().funding(COINS["BTC"]))
    assert reg.get_status(der.OKX_KEY).consecutive_failures == 0
    caido = _client(lambda r: httpx.Response(500, text="down"))
    with pytest.raises(CriptoSpotError):
        asyncio.run(caido.funding(COINS["BTC"]))
    assert reg.get_status(der.OKX_KEY).consecutive_failures == 1
    reg.get_status(der.OKX_KEY).record_success(1.0)


def test_429_agota_reintentos_y_lanza_rate_limit():
    reg = get_data_source_registry()
    reg.get_status(der.OKX_KEY).record_success(1.0)
    calls = {"n": 0}

    def lento(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(429, headers={"Retry-After": "0"}, json={"code": "50011", "msg": "x", "data": []})

    with pytest.raises(UpstreamRateLimited):
        asyncio.run(_client(lento).open_interest(COINS["BTC"]))
    assert calls["n"] == 1 + DEFAULT_MAX_RETRIES
    assert reg.get_status(der.OKX_KEY).consecutive_failures == 1
    reg.get_status(der.OKX_KEY).record_success(1.0)
