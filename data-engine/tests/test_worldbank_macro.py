"""Banco Mundial WDI: fixtures REALES capturados el 2026-12-08 (api.worldbank.org/v2)."""

from __future__ import annotations

import asyncio
import json
from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.services import worldbank_macro_service as svc
from app.services.connectors import worldbank as conn
from app.services.connectors.worldbank import WorldBankClient, WorldBankError
from app.services.data_source_health import get_data_source_registry

FX = Path(__file__).parent / "fixtures" / "worldbank_2026_12_08"
FX2 = Path(__file__).parent / "fixtures" / "worldbank_2026_12_14"
TODAY = date(2026, 12, 8)
PIB = (FX / "NY.GDP.MKTP.CD.json").read_text(encoding="utf-8")
COMERCIO = (FX / "NE.TRD.GNFS.ZS.json").read_text(encoding="utf-8")
IPC = (FX / "FP.CPI.TOTL.ZG.json").read_text(encoding="utf-8")
POB = (FX / "SP.POP.TOTL.json").read_text(encoding="utf-8")
# Captura REAL del 2026-12-14 con la peticion exacta del servicio (ventana
# 2023:2026, 6 paises): el año en curso aun no tiene dato (ultimo: 2025).
CRECIMIENTO = (FX2 / "NY.GDP.MKTP.KD.ZG.json").read_text(encoding="utf-8")
POR_CODE = {
    "NY.GDP.MKTP.CD": PIB,
    "NY.GDP.MKTP.KD.ZG": CRECIMIENTO,
    "NE.TRD.GNFS.ZS": COMERCIO,
    "FP.CPI.TOTL.ZG": IPC,
    "SP.POP.TOTL": POB,
}


@pytest.fixture(autouse=True)
def _limpia_cache():
    svc.clear_cache()
    yield
    svc.clear_cache()


def _client(handler):
    return WorldBankClient(client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def _client_all():
    async def handler(request: httpx.Request) -> httpx.Response:
        for code, text in POR_CODE.items():
            if f"/indicator/{code}" in str(request.url):
                return httpx.Response(200, text=text)
        raise AssertionError(f"URL inesperada: {request.url}")

    return _client(handler)


def test_fixture_real_pib_esp_2025():
    rows = conn.parse_rows(json.loads(PIB))
    esp = [r for r in rows if r.iso3 == "ESP"]
    assert max(esp, key=lambda r: r.year).year == 2025
    assert max(esp, key=lambda r: r.year).value == 1906453309985.88  # identico al PDF
    assert {r.iso3 for r in rows} == {"ESP", "USA", "DEU", "FRA", "GBR", "MEX"}


def test_fixture_real_crecimiento_esp_y_usa():
    rows = conn.parse_rows(json.loads(CRECIMIENTO))
    assert {r.iso3 for r in rows} == {"ESP", "USA", "DEU", "FRA", "GBR", "MEX"}
    esp = svc._ultimo_no_nulo(rows, "ESP")
    assert esp is not None and esp.year == 2025 and esp.value == 2.82495400578509
    usa = svc._ultimo_no_nulo(rows, "USA")
    assert usa is not None and usa.year == 2025 and usa.value == 2.16138195623856
    # [medido] 2026 no existe todavia: nadie devuelve el año en curso.
    assert max(r.year for r in rows) == 2025


def test_conector_pide_rango_y_formato_exactos():
    seen = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["params"] = dict(request.url.params)
        seen["ua"] = request.headers["user-agent"]
        return httpx.Response(200, text=PIB)

    rows = asyncio.run(_client(handler).latest_rows("NY.GDP.MKTP.CD", ("ESP", "USA"), 2023, 2026))
    assert "/country/ESP;USA/indicator/NY.GDP.MKTP.CD" in seen["url"]
    assert seen["params"] == {"format": "json", "per_page": "100", "date": "2023:2026"}
    assert seen["ua"] == "GerarAI-macro/1.0"
    assert "@" not in seen["ua"]
    assert len(rows) == 18


def test_ultimo_no_nulo_salta_el_ano_null():
    # [medido] IPC de USA 2025 viene null: el dato es el de 2024, con su año.
    rows = conn.parse_rows(json.loads(IPC))
    usa = [r for r in rows if r.iso3 == "USA"]
    assert max(usa, key=lambda r: r.year).value is None  # la trampa existe en el fixture
    row = svc._ultimo_no_nulo(rows, "USA")
    assert row is not None and row.year == 2024 and row.value == 2.94952520485207


def test_parse_pages_mayor_que_1_es_error():
    payload = json.loads(PIB)
    payload[0]["pages"] = 2
    with pytest.raises(WorldBankError):
        conn.parse_rows(payload)


def test_parse_mensaje_de_error_no_es_dato():
    with pytest.raises(WorldBankError):
        conn.parse_rows([{"message": [{"id": "120", "key": "Invalid value"}]}])


def test_parse_rango_sin_datos_es_lista_vacia():
    assert conn.parse_rows([{"page": 1, "pages": 1, "total": 0, "lastupdated": "2026-11-11"}, None]) == []


def test_conector_no_200_es_error_registrado():
    reg = get_data_source_registry()
    reg.get_status(conn.REGISTRY_KEY).record_success(1.0)
    before = reg.get_status(conn.REGISTRY_KEY).consecutive_failures
    with pytest.raises(WorldBankError):
        asyncio.run(_client(lambda r: httpx.Response(500, text="x")).latest_rows("X", ("ESP",), 2023, 2026))
    assert reg.get_status(conn.REGISTRY_KEY).consecutive_failures == before + 1
    reg.get_status(conn.REGISTRY_KEY).record_success(1.0)


def test_conector_fallo_de_red_se_registra_en_salud():
    reg = get_data_source_registry()
    reg.get_status(conn.REGISTRY_KEY).record_success(1.0)
    before = reg.get_status(conn.REGISTRY_KEY).consecutive_failures

    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("sin red", request=request)

    with pytest.raises(WorldBankError):
        asyncio.run(_client(handler).latest_rows("X", ("ESP",), 2023, 2026))
    assert reg.get_status(conn.REGISTRY_KEY).consecutive_failures == before + 1
    reg.get_status(conn.REGISTRY_KEY).record_success(1.0)


def test_conector_no_json_es_error():
    with pytest.raises(WorldBankError):
        asyncio.run(
            _client(lambda r: httpx.Response(200, text="<html>")).latest_rows("X", ("ESP",), 2023, 2026)
        )


def test_servicio_ok_con_fuente_periodo_y_atribucion_cc_by():
    out = asyncio.run(svc.get_worldbank_indicators(client=_client_all(), today=TODAY))
    assert out["status"] == "ok"
    # R1 (A3): la UI redondea para su visualizacion y la atribucion lo declara
    # (CC BY 4.0 exige indicar los cambios). Texto fijado.
    assert out["atribucion"].endswith("Datos redondeados para su visualización.")
    # B20 (A3): la atribucion lleva el enlace a la licencia.
    assert "creativecommons.org/licenses/by/4.0/" in out["atribucion"]
    assert len(out["indicators"]) == 30  # 5 indicadores x 6 paises
    por_id = {i["id"]: i for i in out["indicators"]}
    assert por_id["wb_pib_esp"]["valor"] == 1906453309985.88
    assert por_id["wb_pib_esp"]["periodo"] == "2025"
    assert por_id["wb_pib_esp"]["territorio"] == "España"
    assert por_id["wb_crecimiento_esp"]["valor"] == 2.82495400578509
    assert por_id["wb_crecimiento_esp"]["periodo"] == "2025"
    assert por_id["wb_crecimiento_esp"]["unidad"] == "% anual"
    assert por_id["wb_crecimiento_esp"]["estado"] == "ok"
    assert por_id["wb_crecimiento_usa"]["valor"] == 2.16138195623856
    assert por_id["wb_precios_usa"]["periodo"] == "2024"  # 2025 llego null [medido]
    assert por_id["wb_precios_usa"]["valor"] == 2.94952520485207
    assert all(i["fuente"].startswith("Banco Mundial") for i in out["indicators"])


def test_pais_sin_ningun_dato_es_sin_datos_no_cero():
    payload = json.loads(IPC)
    for r in payload[1]:
        if r["countryiso3code"] == "USA":
            r["value"] = None

    async def handler(request: httpx.Request) -> httpx.Response:
        if "/indicator/FP.CPI.TOTL.ZG" in str(request.url):
            return httpx.Response(200, json=payload)
        for code, text in POR_CODE.items():
            if f"/indicator/{code}" in str(request.url):
                return httpx.Response(200, text=text)
        raise AssertionError(str(request.url))

    out = asyncio.run(svc.get_worldbank_indicators(client=_client(handler), today=TODAY))
    por_id = {i["id"]: i for i in out["indicators"]}
    assert por_id["wb_precios_usa"]["estado"] == "sin_datos"
    assert por_id["wb_precios_usa"]["valor"] is None
    assert out["status"] == "partial"


def test_umbral_de_desfase_en_el_borde_literales():
    row_ok = conn.WbRow(iso3="ESP", year=2024, value=1.0)  # today.year - 2
    row_viejo = conn.WbRow(iso3="ESP", year=2023, value=1.0)  # today.year - 3: borde
    ok = svc.build_indicator(svc.SPECS[0], "ESP", "España", row_ok, TODAY)
    viejo = svc.build_indicator(svc.SPECS[0], "ESP", "España", row_viejo, TODAY)
    assert ok["estado"] == "ok"
    assert viejo["estado"] == "desfasado"
    assert "2023" in viejo["aviso"]


def test_servicio_api_caida_es_unavailable_con_atribucion_y_sin_cifra():
    out = asyncio.run(
        svc.get_worldbank_indicators(client=_client(lambda r: httpx.Response(503, text="x")), today=TODAY)
    )
    assert out["status"] == "unavailable"
    assert "CC BY 4.0" in out["atribucion"]
    assert len(out["indicators"]) == 30
    assert all(i["estado"] == "no_disponible" and i["valor"] is None for i in out["indicators"])


def test_cache_segundos_literales():
    calls = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        for code, text in POR_CODE.items():
            if f"/indicator/{code}" in str(request.url):
                return httpx.Response(200, text=text)
        raise AssertionError(str(request.url))

    reloj = [1000.0]
    client = _client(handler)
    asyncio.run(svc.get_worldbank_indicators(client=client, today=TODAY, monotonic=lambda: reloj[0]))
    assert len(calls) == 5  # una llamada por indicador, todos los paises a la vez
    reloj[0] += 86399
    asyncio.run(svc.get_worldbank_indicators(client=client, today=TODAY, monotonic=lambda: reloj[0]))
    assert len(calls) == 5
    reloj[0] += 2
    asyncio.run(svc.get_worldbank_indicators(client=client, today=TODAY, monotonic=lambda: reloj[0]))
    assert len(calls) == 10


def test_ruta_worldbank_devuelve_el_resultado_del_servicio(monkeypatch):
    from main import app

    esperado = {"status": "ok", "atribucion": "x", "indicators": []}

    async def fake(*_a, **_k):
        return esperado

    monkeypatch.setattr(svc, "get_worldbank_indicators", fake)
    resp = TestClient(app).get("/api/macro-calendar/worldbank")
    assert resp.status_code == 200
    assert resp.json() == esperado


def test_source_row_lista_para_el_registro_unico():
    out = asyncio.run(svc.get_worldbank_indicators(client=_client_all(), today=TODAY))
    fila = svc.source_row(out)
    assert fila["id"] == "worldbank"
    assert fila["periodo"] == "2025"
    assert fila["actualizado"] == "2025"
    assert fila["estado"] == "ok"
    assert "CC BY 4.0" in fila["licencia"]


def test_status_desfasado_cuando_todo_esta_desfasado():
    # Con todos los datos publicados pero viejos el estado global es
    # "desfasado" (no "partial": no falta nada, esta viejo).
    out = asyncio.run(svc.get_worldbank_indicators(client=_client_all(), today=date(2030, 12, 8)))
    assert all(i["estado"] == "desfasado" for i in out["indicators"])
    assert out["status"] == "desfasado"


def test_todos_sin_datos_es_unavailable():
    # B22 (A3): si ningun pais tiene dato en ningun indicador, el estado
    # global es unavailable (no "ok" ni "partial").
    payload = json.loads(PIB)
    for r in payload[1]:
        r["value"] = None
    vacio = json.dumps(payload)

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=vacio)

    out = asyncio.run(svc.get_worldbank_indicators(client=_client(handler), today=TODAY))
    assert all(i["estado"] == "sin_datos" for i in out["indicators"])
    assert out["status"] == "unavailable"
