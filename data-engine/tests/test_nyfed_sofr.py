"""SOFR NY Fed: fixtures REALES capturados el 2026-12-08 (API markets.newyorkfed.org)."""

from __future__ import annotations

import asyncio
import json
from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.services import sofr_macro_service as svc
from app.services.connectors import nyfed_sofr as conn
from app.services.connectors.nyfed_sofr import NyfedClient, NyfedError
from app.services.data_source_health import get_data_source_registry

FX = Path(__file__).parent / "fixtures" / "nyfed_2026_12_08"
TODAY = date(2026, 12, 8)
SOFRAI = (FX / "sofrai.json").read_text(encoding="utf-8")
SOFR = (FX / "sofr.json").read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def _limpia_cache():
    svc.clear_cache()
    yield
    svc.clear_cache()


def _client(handler):
    return NyfedClient(client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def _client_both():
    async def handler(request: httpx.Request) -> httpx.Response:
        if "/sofrai/" in str(request.url):
            return httpx.Response(200, text=SOFRAI)
        return httpx.Response(200, text=SOFR)

    return _client(handler)


def test_ultimo_de_fecha_maxima_no_el_primero():
    # La API devuelve descendente; el parseo toma fecha maxima (sin asumir orden).
    payload = json.loads(SOFR)
    payload["refRates"] = list(reversed(payload["refRates"]))
    entry = conn._ultimo(payload, "SOFR")
    assert entry is not None
    assert entry["effectiveDate"] == "2026-12-04"
    assert entry["percentRate"] == 3.91


def test_ultimo_filtra_otros_tipos_y_vacio_es_none():
    assert conn._ultimo({"refRates": [{"type": "EFFR", "effectiveDate": "2026-12-04"}]}, "SOFR") is None
    assert conn._ultimo({"refRates": []}, "SOFR") is None
    with pytest.raises(NyfedError):
        conn._ultimo({"otra": []}, "SOFR")


def test_num_ausente_es_none_y_no_numerico_es_error():
    assert conn._num(None) is None
    assert conn._num(3.91) == 3.91
    assert conn._num("3.93468") == 3.93468
    with pytest.raises(NyfedError):
        conn._num("N/A")


def test_conector_sofr_pide_siempre_rango_explicito():
    seen = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["params"] = dict(request.url.params)
        seen["ua"] = request.headers["user-agent"]
        return httpx.Response(200, text=SOFR)

    fecha, valor = asyncio.run(_client(handler).latest_sofr(TODAY))
    assert seen["params"]["startDate"] == "2026-11-28"  # today - 10 dias, literal
    assert seen["params"]["endDate"] == "2026-12-08"
    assert seen["params"]["type"] == "rate"
    assert seen["ua"] == "GerarAI-macro/1.0"
    assert "@" not in seen["ua"]
    assert fecha == date(2026, 12, 4)
    assert valor == 3.91


def test_conector_sofrai_medias_reales():
    fecha, a30, a90, a180 = asyncio.run(_client(lambda r: httpx.Response(200, text=SOFRAI)).latest_averages())
    assert fecha == date(2026, 12, 7)
    assert a30 == 3.93468  # identico a lo medido en el PDF
    assert a90 == 3.89790
    assert a180 == 3.79018


def test_conector_respuesta_vacia_es_none_no_error():
    # Medido: /sofr sin rango devuelve {"refRates": []} (vacio, no error).
    fecha, valor = asyncio.run(
        _client(lambda r: httpx.Response(200, text='{ "refRates": [ ] }')).latest_sofr(TODAY)
    )
    assert fecha is None and valor is None


def test_conector_no_200_es_error_registrado():
    reg = get_data_source_registry()
    reg.get_status(conn.REGISTRY_KEY).record_success(1.0)
    before = reg.get_status(conn.REGISTRY_KEY).consecutive_failures
    with pytest.raises(NyfedError):
        asyncio.run(_client(lambda r: httpx.Response(500, text="x")).latest_averages())
    assert reg.get_status(conn.REGISTRY_KEY).consecutive_failures == before + 1
    reg.get_status(conn.REGISTRY_KEY).record_success(1.0)


def test_conector_no_json_es_error():
    with pytest.raises(NyfedError):
        asyncio.run(_client(lambda r: httpx.Response(200, text="<html>")).latest_averages())


def test_indicador_ok_con_fuente_fecha_y_atribucion():
    out = asyncio.run(svc.get_sofr_indicators(client=_client_both(), today=TODAY))
    assert out["status"] == "ok"
    # N16: aviso especifico de Reference Rates VERBATIM (corchetes
    # cumplimentados, sin año) y aviso DTCC VERBATIM [leidos 2026-12-08 de
    # newyorkfed.org/privacy/termsofuse]. La atribucion generica con (c) NO
    # aplica a SOFR porque los terminos dan forma especifica.
    assert out["atribucion"] == (
        "The SOFR data and SOFR Averages data is subject to the Terms of Use "
        "posted at newyorkfed.org. The New York Fed is not responsible for "
        "publication of the SOFR data and SOFR Averages data by GerarAI, does "
        "not sanction or endorse any particular republication, and has no "
        "liability for your use."
    )
    assert out["aviso_dtcc"] == (
        "The Secured Overnight Financing Rate (SOFR) Data and Broad General "
        "Collateral Rate (BGCR) Data are calculated using data provided under "
        "a license granted to the New York Fed by DTCC Solutions LLC "
        "(“Solutions”), an affiliate of The Depository Trust & Clearing "
        "Corporation. Solutions, its affiliates, and third parties from which "
        "they obtained data have no liability for the content of this material."
    )
    por_id = {i["id"]: i for i in out["indicators"]}
    assert por_id["sofr"]["valor"] == 3.91
    assert por_id["sofr"]["periodo"] == "2026-12-04"
    assert por_id["sofr_media_30"]["valor"] == 3.93468
    assert por_id["sofr_media_30"]["periodo"] == "2026-12-07"
    assert por_id["sofr_media_180"]["valor"] == 3.79018
    assert all(i["fuente"] == "Federal Reserve Bank of New York" for i in out["indicators"])


def test_campo_ausente_es_sin_datos_no_cero():
    payload = json.loads(SOFRAI)
    del payload["refRates"][0]["average90day"]

    async def handler(request: httpx.Request) -> httpx.Response:
        if "/sofrai/" in str(request.url):
            return httpx.Response(200, json=payload)
        return httpx.Response(200, text=SOFR)

    out = asyncio.run(svc.get_sofr_indicators(client=_client(handler), today=TODAY))
    por_id = {i["id"]: i for i in out["indicators"]}
    assert por_id["sofr_media_90"]["estado"] == "sin_datos"
    assert por_id["sofr_media_90"]["valor"] is None
    assert out["status"] == "partial"


def test_umbral_de_desfase_en_el_borde_dias_literales():
    snap = {
        "sofr_date": date(2026, 12, 4),
        "sofr_rate": 3.91,
        "averages_date": date(2026, 12, 7),
        "average_30": 3.93468,
        "average_90": 3.89790,
        "average_180": 3.79018,
    }
    ok = svc.build_indicator(svc.SPECS[0], snap, date(2026, 12, 11))  # 7 dias
    assert ok["estado"] == "ok"
    viejo = svc.build_indicator(svc.SPECS[0], snap, date(2026, 12, 12))  # 8 dias
    assert viejo["estado"] == "desfasado"
    assert "2026-12-04" in viejo["aviso"]


def test_servicio_api_caida_es_unavailable_con_atribucion_y_sin_cifra():
    out = asyncio.run(
        svc.get_sofr_indicators(client=_client(lambda r: httpx.Response(503, text="x")), today=TODAY)
    )
    assert out["status"] == "unavailable"
    assert out["atribucion"] == svc.AVISO_NYFED_EN
    assert out["aviso_dtcc"] == svc.AVISO_DTCC_EN
    assert all(i["estado"] == "no_disponible" and i["valor"] is None for i in out["indicators"])


def test_cache_segundos_literales():
    calls = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if "/sofrai/" in str(request.url):
            return httpx.Response(200, text=SOFRAI)
        return httpx.Response(200, text=SOFR)

    reloj = [1000.0]
    client = _client(handler)
    asyncio.run(svc.get_sofr_indicators(client=client, today=TODAY, monotonic=lambda: reloj[0]))
    assert len(calls) == 2  # sofr + sofrai en la primera llamada
    reloj[0] += 3599
    asyncio.run(svc.get_sofr_indicators(client=client, today=TODAY, monotonic=lambda: reloj[0]))
    assert len(calls) == 2
    reloj[0] += 2
    asyncio.run(svc.get_sofr_indicators(client=client, today=TODAY, monotonic=lambda: reloj[0]))
    assert len(calls) == 4


def test_ruta_sofr_devuelve_el_resultado_del_servicio(monkeypatch):
    from main import app

    esperado = {"status": "ok", "atribucion": "x", "indicators": []}

    async def fake(*_a, **_k):
        return esperado

    monkeypatch.setattr(svc, "get_sofr_indicators", fake)
    resp = TestClient(app).get("/api/macro-calendar/sofr")
    assert resp.status_code == 200
    assert resp.json() == esperado


def test_source_row_lista_para_el_registro_unico():
    out = asyncio.run(svc.get_sofr_indicators(client=_client_both(), today=TODAY))
    fila = svc.source_row(out)
    assert fila["id"] == "nyfed"
    assert fila["periodo"] == "2026-12-07"
    assert fila["actualizado"] == "2026-12-07"
    assert fila["estado"] == "ok"
    assert "licencia" in fila and fila["licencia"]


def test_conector_sofrai_pide_limit_sin_rango():
    # N9: las medias se piden con limit (sin fechas) [medido: /sofrai acepta
    # limit=N sin rango]; un mutante que quite el limit o pida fechas muere.
    seen = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["params"] = dict(request.url.params)
        return httpx.Response(200, text=SOFRAI)

    asyncio.run(_client(handler).latest_averages())
    assert seen["params"] == {"type": "rate", "limit": "5"}
    assert "startDate" not in seen["params"]
    assert "endDate" not in seen["params"]


def test_status_desfasado_cuando_todo_esta_desfasado():
    # N20: con todos los datos publicados pero viejos el estado global es
    # "desfasado" (no "partial": no falta nada, esta viejo).
    out = asyncio.run(svc.get_sofr_indicators(client=_client_both(), today=date(2026, 12, 15)))
    assert all(i["estado"] == "desfasado" for i in out["indicators"])
    assert out["status"] == "desfasado"
