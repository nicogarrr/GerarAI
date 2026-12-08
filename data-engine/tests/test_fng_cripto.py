"""Fear & Greed Index cripto (alternative.me): fixture REAL capturado el 2026-12-08."""

from __future__ import annotations

import asyncio
import json
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.services import cripto_sentiment_service as svc
from app.services.connectors import fng_alternative as conn
from app.services.connectors.fng_alternative import FngClient, FngError, FngPoint, parse_fng
from app.services.data_source_health import get_data_source_registry

FX = Path(__file__).parent / "fixtures" / "fng_2026_12_08"
TODAY = date(2026, 12, 8)


@pytest.fixture(autouse=True)
def _limpia_cache():
    svc.clear_cache()
    yield
    svc.clear_cache()


def load(name: str):
    return json.loads((FX / name).read_text(encoding="utf-8"))


def points():
    return parse_fng(load("fng_limit10.json"))


def test_parse_fixture_real_fng():
    p = points()
    # Medido 2026-12-08: ultimo valor 7 "Extreme Fear" del 2026-12-08; anterior 6.
    assert p[-1] == FngPoint(dia=date(2026, 12, 8), value=7, classification="Extreme Fear")
    assert p[-2].value == 6 and p[-2].dia == date(2026, 12, 7)
    assert all(0 <= x.value <= 100 for x in p)


def test_parse_value_y_timestamp_strings_se_convierten():
    # La API manda strings: "7" y "1796688000" (medido 2026-12-08).
    p = parse_fng({"data": [{"value": "55", "value_classification": "Neutral", "timestamp": "1796688000"}]})
    assert p[0].value == 55 and p[0].dia == date(2026, 12, 8) and p[0].classification == "Neutral"


def test_parse_valor_no_numerico_es_error_no_cero():
    with pytest.raises(FngError):
        parse_fng({"data": [{"value": "mucho", "value_classification": "Fear", "timestamp": "1796688000"}]})


def test_parse_valor_fuera_de_0_100_es_error():
    with pytest.raises(FngError):
        parse_fng({"data": [{"value": "101", "value_classification": "Greed", "timestamp": "1796688000"}]})
    with pytest.raises(FngError):
        parse_fng({"data": [{"value": "-1", "value_classification": "Fear", "timestamp": "1796688000"}]})


def test_parse_sin_lista_data_es_error():
    with pytest.raises(FngError):
        parse_fng({"name": "Fear and Greed Index"})
    with pytest.raises(FngError):
        parse_fng([1, 2, 3])


def test_indicador_ok_con_fuente_dia_y_clasificacion():
    ind = svc.build_indicator(points(), TODAY)
    assert ind["estado"] == "ok" and ind["aviso"] is None
    assert (ind["valor"], ind["periodo"], ind["clasificacion"]) == (7, "2026-12-08", "Extreme Fear")
    assert (ind["fuente"], ind["actualizado"], ind["territorio"]) == (
        "alternative.me",
        "2026-12-08",
        "Global",
    )
    assert "alternative.me" in ind["fuente_url"]


def test_lista_vacia_es_sin_datos_no_un_numero():
    ind = svc.build_indicator([], TODAY)
    assert ind["estado"] == "sin_datos" and ind["valor"] is None
    assert "No se muestra ninguna cifra" in ind["aviso"]


def test_umbral_de_desfase_en_el_borde_dias_literales():
    assert svc.MAX_AGE_DAYS_DAILY == 3
    dia = date(2026, 12, 8)
    one = [FngPoint(dia=dia, value=7, classification="Extreme Fear")]
    at_limit = svc.build_indicator(one, dia + timedelta(days=3))
    over = svc.build_indicator(one, dia + timedelta(days=4))
    assert at_limit["estado"] == "ok"
    assert over["estado"] == "desfasado" and "desfasado" in over["aviso"] and over["valor"] == 7


def _client(handler) -> FngClient:
    return FngClient(httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def test_conector_pide_exactamente_los_parametros_declarados():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(dict(request.url.params))
        assert request.headers["user-agent"] == "GerarAI-macro/1.0"
        assert "@" not in request.headers["user-agent"]
        return httpx.Response(200, json=load("fng_limit10.json"))

    asyncio.run(_client(handler).fng(10))
    assert seen == {"limit": "10"}


def test_conector_no_json_es_error():
    with pytest.raises(FngError):
        asyncio.run(_client(lambda r: httpx.Response(200, text="<html>")).fng(10))


def test_conector_ok_registra_exito_en_el_registro():
    reg = get_data_source_registry()
    reg.get_status(conn.REGISTRY_KEY).record_failure("fallo previo de prueba")
    asyncio.run(_client(lambda r: httpx.Response(200, json=load("fng_limit10.json"))).fng(10))
    assert reg.get_status(conn.REGISTRY_KEY).consecutive_failures == 0


def test_conector_error_registra_fallo():
    reg = get_data_source_registry()
    reg.get_status(conn.REGISTRY_KEY).record_success(1.0)
    before = reg.get_status(conn.REGISTRY_KEY).consecutive_failures
    with pytest.raises(FngError):
        asyncio.run(_client(lambda r: httpx.Response(500, text="down")).fng(10))
    assert reg.get_status(conn.REGISTRY_KEY).consecutive_failures == before + 1
    reg.get_status(conn.REGISTRY_KEY).record_success(1.0)


def test_servicio_ok():
    out = asyncio.run(
        svc.get_fng_indicator(_client(lambda r: httpx.Response(200, json=load("fng_limit10.json"))), TODAY)
    )
    assert out["status"] == "ok"
    assert [i["id"] for i in out["indicators"]] == ["fng_cripto"]


def test_servicio_api_caida_es_unavailable_sin_cifra():
    out = asyncio.run(svc.get_fng_indicator(_client(lambda r: httpx.Response(500, text="down")), TODAY))
    assert out["status"] == "unavailable"
    assert out["indicators"][0]["valor"] is None and out["indicators"][0]["estado"] == "no_disponible"


def test_cache_segundos_literales():
    llamadas = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        llamadas["n"] += 1
        return httpx.Response(200, json=load("fng_limit10.json"))

    reloj = {"t": 1000.0}
    asyncio.run(svc.get_fng_indicator(_client(handler), TODAY, monotonic=lambda: reloj["t"]))
    n_tras_primera = llamadas["n"]
    reloj["t"] += svc.CACHE_TTL_SECONDS - 1  # 3599 s: dentro de la cache
    asyncio.run(svc.get_fng_indicator(_client(handler), TODAY, monotonic=lambda: reloj["t"]))
    assert llamadas["n"] == n_tras_primera
    reloj["t"] += 1  # 3600 s = 1 h: caducada
    asyncio.run(svc.get_fng_indicator(_client(handler), TODAY, monotonic=lambda: reloj["t"]))
    assert llamadas["n"] > n_tras_primera
    assert svc.CACHE_TTL_SECONDS == 3600


def test_servicio_desfasado_no_es_status_ok():
    out = asyncio.run(
        svc.get_fng_indicator(
            _client(lambda r: httpx.Response(200, json=load("fng_limit10.json"))), date(2026, 12, 20)
        )
    )
    assert out["status"] == "partial" and out["indicators"][0]["estado"] == "desfasado"


def test_ruta_sentimiento_devuelve_el_resultado_del_servicio(monkeypatch):
    from main import app

    async def fake(*_a, **_k):
        return {"status": "ok", "indicators": []}

    monkeypatch.setattr(svc, "get_fng_indicator", fake)
    r = TestClient(app).get("/api/cripto/sentimiento")
    assert r.status_code == 200 and r.json() == {"status": "ok", "indicators": []}


def test_source_row_lista_para_el_registro_unico():
    out = asyncio.run(
        svc.get_fng_indicator(_client(lambda r: httpx.Response(200, json=load("fng_limit10.json"))), TODAY)
    )
    row = svc.source_row(out)
    assert row["id"] == "fng_alternative" and row["fuente"] == "alternative.me"
    assert row["periodo"] == "2026-12-08" and row["estado"] == "ok"
    assert "alternative.me" in row["licencia"]


def test_el_dia_del_timestamp_es_utc_aunque_el_proceso_corra_en_otra_zona(monkeypatch):
    # 1796688000 = 2026-12-08 00:00:00 UTC = 2026-12-07 19:00 en Nueva York.
    import time

    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    try:
        out = parse_fng(
            {"data": [{"value": "7", "value_classification": "Extreme Fear", "timestamp": "1796688000"}]}
        )
    finally:
        monkeypatch.undo()
        time.tzset()
    assert out[0].dia == date(2026, 12, 8)


def test_fecha_futura_es_desfasado_no_ok():
    one = [FngPoint(dia=date(2026, 12, 9), value=7, classification="Extreme Fear")]
    ind = svc.build_indicator(one, TODAY)
    assert ind["estado"] == "desfasado" and "desfasado" in ind["aviso"]
    # El dia de hoy y el borde de 3 dias siguen siendo ok.
    assert svc.build_indicator(one, date(2026, 12, 9))["estado"] == "ok"
    assert svc.build_indicator(one, date(2026, 12, 12))["estado"] == "ok"
    assert svc.build_indicator(one, date(2026, 12, 13))["estado"] == "desfasado"


def test_429_agotado_en_el_servicio_es_unavailable_sin_cifra_y_no_se_cachea():
    from app.services.connectors.base import UpstreamRateLimited

    class Limited:
        calls = 0

        async def fng(self, limit):
            Limited.calls += 1
            raise UpstreamRateLimited("429")

    out = asyncio.run(svc.get_fng_indicator(Limited(), TODAY))
    assert out["status"] == "unavailable"
    assert out["indicators"][0]["valor"] is None and out["indicators"][0]["estado"] == "no_disponible"
    asyncio.run(svc.get_fng_indicator(Limited(), TODAY))
    assert Limited.calls == 2
