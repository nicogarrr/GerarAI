"""Crypto Fear & Greed (Alternative.me): fixture REAL capturado el 2026-12-08 (limit=3)."""

from __future__ import annotations

import asyncio
import json
from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.services import fng_macro_service as svc
from app.services.connectors import fng as conn
from app.services.connectors.fng import FngClient, FngError, FngPoint, parse
from app.services.data_source_health import get_data_source_registry

REAL = json.loads(
    (Path(__file__).parent / "fixtures" / "fng_2026_12_08" / "fng_limit3.json").read_text(encoding="utf-8")
)
TODAY = date(2026, 12, 8)


@pytest.fixture(autouse=True)
def _limpia_cache():
    svc.clear_cache()
    yield
    svc.clear_cache()


def _client(handler) -> FngClient:
    return FngClient(client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def _ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=REAL)


def _payload(value="50", ts="1796688000", cls="Neutral", error=None):
    return {
        "data": [{"value": value, "value_classification": cls, "timestamp": ts}],
        "metadata": {"error": error},
    }


def test_parse_real_valor_string_dia_utc_y_orden():
    pts = parse(REAL)
    assert pts[0] == FngPoint(date(2026, 12, 8), 7, "Extreme Fear")
    assert [p.day for p in pts] == [date(2026, 12, 8), date(2026, 12, 7), date(2026, 12, 6)]


def test_valor_cero_y_cien_son_validos_y_fuera_de_rango_es_error():
    assert parse(_payload("0"))[0].value == 0
    assert parse(_payload("100"))[0].value == 100
    for bad in ("101", "-1", "abc", ""):
        with pytest.raises(FngError):
            parse(_payload(bad))


@pytest.mark.parametrize(
    "payload",
    [None, [], {"data": None}, {"x": 1}, _payload(error="rate limited"), {"data": [{"value": "5"}]}],
)
def test_formato_inesperado_o_error_declarado(payload):
    with pytest.raises(FngError):
        parse(payload)


def test_el_conector_pide_exactamente_limit_2_json():
    seen: list[httpx.URL] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url)
        return _ok(request)

    asyncio.run(svc.get_fng_indicators(_client(handler), TODAY))
    assert len(seen) == 1 and str(seen[0].copy_with(query=None)) == "https://api.alternative.me/fng/"
    assert dict(seen[0].params) == {"limit": "2", "format": "json"}


def test_user_agent_neutro_sin_correo():
    assert conn._HEADERS["User-Agent"] == "GerarAI-macro/1.0"


def test_indicador_real_con_dia_clasificacion_y_atribucion():
    r = asyncio.run(svc.get_fng_indicators(_client(_ok), TODAY))
    ind = r["indicators"][0]
    assert r["status"] == "ok" and ind["estado"] == "ok"
    assert (ind["valor"], ind["periodo"], ind["periodo_texto"]) == (7, "2026-12-08", "8 de diciembre de 2026")
    assert (ind["clasificacion"], ind["clasificacion_original"]) == ("Miedo extremo", "Extreme Fear")
    assert r["atribucion"] == (
        "Fuente: Alternative.me, Crypto Fear & Greed Index (alternative.me/crypto/fear-and-greed-index/). "
        "GerarAI no es Alternative.me ni está afiliado a ellos."
    )
    assert ind["fuente_url"] == "https://alternative.me/crypto/fear-and-greed-index/"


@pytest.mark.parametrize(
    ("en", "es"),
    [
        ("Extreme Fear", "Miedo extremo"),
        ("Fear", "Miedo"),
        ("Neutral", "Neutral"),
        ("Greed", "Codicia"),
        ("Extreme Greed", "Codicia extrema"),
    ],
)
def test_traduccion_de_las_cinco_clasificaciones(en, es):
    assert svc.build_indicator([FngPoint(TODAY, 50, en)], TODAY)["clasificacion"] == es


def test_clasificacion_desconocida_se_muestra_tal_cual_no_inventada():
    assert svc.build_indicator([FngPoint(TODAY, 50, "Euphoria")], TODAY)["clasificacion"] == "Euphoria"


def test_umbral_de_desfase_3_dias_literales_y_fecha_futura():
    pts = [FngPoint(date(2026, 12, 5), 40, "Fear")]
    assert svc.build_indicator(pts, date(2026, 12, 8))["estado"] == "ok"
    old = svc.build_indicator(pts, date(2026, 12, 9))
    assert old["estado"] == "desfasado" and "5 de diciembre de 2026" in old["aviso"] and old["valor"] == 40
    assert svc.build_indicator([FngPoint(date(2026, 12, 9), 40, "Fear")], TODAY)["estado"] == "desfasado"


def test_sin_puntos_es_sin_datos_sin_cifra():
    ind = svc.build_indicator([], TODAY)
    assert ind["estado"] == "sin_datos" and ind["valor"] is None


def test_cache_caduca_a_la_hora_en_segundos_literales():
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return _ok(request)

    now = [1000.0]
    clock = lambda: now[0]  # noqa: E731
    client = _client(handler)
    asyncio.run(svc.get_fng_indicators(client, TODAY, clock))
    now[0] += 3599
    asyncio.run(svc.get_fng_indicators(client, TODAY, clock))
    assert len(calls) == 1
    now[0] += 2
    asyncio.run(svc.get_fng_indicators(client, TODAY, clock))
    assert len(calls) == 2


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500, text="x"),
        httpx.Response(404, text="x"),
        httpx.Response(200, text="<html>"),
        httpx.Response(200, json=_payload(error="limit")),
    ],
)
def test_fallos_son_no_disponible_sin_cifra_y_no_se_cachean(response):
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return response

    client = _client(handler)
    r = asyncio.run(svc.get_fng_indicators(client, TODAY))
    assert r["status"] == "unavailable" and r["indicators"][0]["valor"] is None
    assert r["indicators"][0]["estado"] == "no_disponible"
    primera = len(calls)  # los 5xx se reintentan: varias llamadas por intento
    asyncio.run(svc.get_fng_indicators(client, TODAY))
    assert len(calls) == 2 * primera


def test_registro_de_salud_fallo_y_exito():
    st = get_data_source_registry().get_status(conn.REGISTRY_KEY)
    st.record_success(1.0)
    asyncio.run(svc.get_fng_indicators(_client(lambda r: httpx.Response(500, text="x")), TODAY))
    assert st.consecutive_failures == 1
    svc.clear_cache()
    asyncio.run(svc.get_fng_indicators(_client(_ok), TODAY))
    assert st.consecutive_failures == 0


def test_ruta_fng_devuelve_el_resultado_del_servicio(monkeypatch):
    from main import app

    async def fake():
        return {"status": "ok", "atribucion": "a", "indicators": []}

    monkeypatch.setattr(svc, "get_fng_indicators", fake)
    r = TestClient(app).get("/api/macro-calendar/fng")
    assert r.status_code == 200 and r.json()["atribucion"] == "a"


def test_source_row():
    row = svc.source_row(asyncio.run(svc.get_fng_indicators(_client(_ok), TODAY)))
    assert row["id"] == "fng" and row["periodo"] == "2026-12-08" and row["estado"] == "ok"
