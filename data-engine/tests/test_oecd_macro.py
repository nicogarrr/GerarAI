"""OCDE SDMX: fixture REAL capturado el 2026-12-08 (sdmx.oecd.org/public/rest/v1)."""

from __future__ import annotations

import asyncio
import json
from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.services import oecd_macro_service as svc
from app.services.connectors import oecd_sdmx as conn
from app.services.connectors.oecd_sdmx import OecdClient, OecdError
from app.services.data_source_health import get_data_source_registry

FX = Path(__file__).parent / "fixtures" / "oecd_2026_12_08"
FX2 = Path(__file__).parent / "fixtures" / "oecd_2026_12_14"
TODAY = date(2026, 12, 8)
UNE = (FX / "une_m.json").read_text(encoding="utf-8")
# Captura REAL del 2026-12-14: IPC interanual nacional, todos los articulos,
# peticion exacta del servicio (lastNObservations=4, 6 paises).
CPI = (FX2 / "cpi_yoy.json").read_text(encoding="utf-8")


def _client_all():
    """Cliente que sirve cada dataset por su dataflow."""

    async def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "DF_IALFS_UNE_M" in url:
            return httpx.Response(200, text=UNE)
        if "DF_PRICES_ALL" in url:
            return httpx.Response(200, text=CPI)
        raise AssertionError(f"URL inesperada: {url}")

    return _client(handler)


@pytest.fixture(autouse=True)
def _limpia_cache():
    svc.clear_cache()
    yield
    svc.clear_cache()


def _client(handler):
    return OecdClient(client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def test_fixture_real_ultimos_meses():
    rows = conn.parse_observations(json.loads(UNE))
    ultimos = {r.iso3: r for r in rows if r.value is not None}
    assert svc._ultimo_no_nulo(rows, "ESP").period == "2026-10"
    assert svc._ultimo_no_nulo(rows, "ESP").value == 10.3
    assert svc._ultimo_no_nulo(rows, "USA").period == "2026-11"
    assert svc._ultimo_no_nulo(rows, "USA").value == 4.0
    assert svc._ultimo_no_nulo(rows, "MEX").value == 2.894772  # decimales publicados, sin redondear
    assert set(ultimos) == {"ESP", "USA", "DEU", "FRA", "GBR", "MEX"}


def test_fixture_real_ipc_ultimos_meses():
    rows = conn.parse_observations(json.loads(CPI))
    esp = svc._ultimo_no_nulo(rows, "ESP")
    assert esp is not None and esp.period == "2025-12" and esp.value == 2.924468
    gbr = svc._ultimo_no_nulo(rows, "GBR")
    assert gbr is not None and gbr.period == "2026-10" and gbr.value == 3.7
    # [medido] MEX llega con mucho mas retraso que el resto: 2024-07.
    mex = svc._ultimo_no_nulo(rows, "MEX")
    assert mex is not None and mex.period == "2024-07" and mex.value == 5.566164


def test_fixture_real_ipc_usa_hueco_de_un_mes():
    # [medido 2026-12-14] a USA le falta 2026-10 entre 2026-09 y 2026-11: el
    # ultimo dato es el periodo maximo, no el mes contiguo anterior a hoy.
    rows = conn.parse_observations(json.loads(CPI))
    periodos = sorted(r.period for r in rows if r.iso3 == "USA")
    assert "2026-10" not in periodos
    usa = svc._ultimo_no_nulo(rows, "USA")
    assert usa is not None and usa.period == "2026-11" and usa.value == 3.677011


def test_conector_pide_clave_y_params_exactos():
    seen = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["params"] = dict(request.url.params)
        seen["accept"] = request.headers["accept"]
        seen["ua"] = request.headers["user-agent"]
        return httpx.Response(200, text=UNE)

    asyncio.run(_client(handler).latest_rows(svc.FLOW, svc.KEY, svc.LAST_N))
    assert "/data/OECD.SDD.TPS,DSD_LFS@DF_IALFS_UNE_M/" in seen["url"]
    assert "ESP+USA+DEU+FRA+GBR+MEX....Y._T.Y_GE15..M" in seen["url"]
    # camelCase: el snake_case dimension_at_observation da 403 [medido]
    assert seen["params"] == {"lastNObservations": "4", "dimensionAtObservation": "AllDimensions"}
    assert seen["accept"] == "application/vnd.sdmx.data+json;version=2.0.0"
    assert seen["ua"] == "GerarAI-macro/1.0"
    assert "@" not in seen["ua"]


def test_ultimo_no_nulo_salta_el_mes_null():
    payload = json.loads(UNE)
    dims = payload["data"]["structures"][0]["dimensions"]["observation"]
    vals = [[v["id"] for v in d.get("values", [])] for d in dims]
    names = [d["id"] for d in dims]
    nulados = 0
    for key, obs in payload["data"]["dataSets"][0]["observations"].items():
        idx = [int(x) for x in key.split(":")]
        rec = dict(zip(names, [vals[i][j] for i, j in enumerate(idx)]))
        if rec["REF_AREA"] == "USA" and rec["TIME_PERIOD"] == "2026-11":
            obs[0] = None
            nulados += 1
    assert nulados == 1
    row = svc._ultimo_no_nulo(conn.parse_observations(payload), "USA")
    assert row is not None and row.period == "2026-10" and row.value == 4.1


def test_conector_no_200_es_error_registrado():
    reg = get_data_source_registry()
    reg.get_status(conn.REGISTRY_KEY).record_success(1.0)
    before = reg.get_status(conn.REGISTRY_KEY).consecutive_failures
    with pytest.raises(OecdError):
        asyncio.run(_client(lambda r: httpx.Response(500, text="x")).latest_rows("F", "K", 4))
    assert reg.get_status(conn.REGISTRY_KEY).consecutive_failures == before + 1
    reg.get_status(conn.REGISTRY_KEY).record_success(1.0)


def test_conector_fallo_de_red_se_registra_en_salud():
    reg = get_data_source_registry()
    reg.get_status(conn.REGISTRY_KEY).record_success(1.0)
    before = reg.get_status(conn.REGISTRY_KEY).consecutive_failures

    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("sin red", request=request)

    with pytest.raises(OecdError):
        asyncio.run(_client(handler).latest_rows("F", "K", 4))
    assert reg.get_status(conn.REGISTRY_KEY).consecutive_failures == before + 1
    reg.get_status(conn.REGISTRY_KEY).record_success(1.0)


def test_conector_no_json_es_error():
    with pytest.raises(OecdError):
        asyncio.run(_client(lambda r: httpx.Response(200, text="<html>")).latest_rows("F", "K", 4))


def test_parse_estructura_rota_es_error():
    with pytest.raises(OecdError):
        conn.parse_observations({"data": {}})


def test_servicio_ok_con_fuente_periodo_y_cita():
    out = asyncio.run(svc.get_oecd_indicators(client=_client_all(), today=TODAY))
    # Todo publicado pero con paises desfasados (MEX 2024-07 en el IPC): el
    # estado global del servicio es "desfasado", no "ok" ni "partial".
    assert out["status"] == "desfasado"
    # Cita exigida por dataset: OECD (año), dataset, fuente, fecha de consulta.
    assert out["atribucion"] == (
        "OECD (2026), Monthly unemployment rates (OECD.SDD.TPS, DSD_LFS@DF_IALFS_UNE_M), "
        "https://sdmx.oecd.org/public/rest/v1/data/OECD.SDD.TPS,DSD_LFS@DF_IALFS_UNE_M "
        "(consultado el 2026-12-08). "
        "OECD (2026), Consumer price indices (CPIs, HICPs), COICOP 1999 "
        "(OECD.SDD.TPS, DSD_PRICES@DF_PRICES_ALL), "
        "https://sdmx.oecd.org/public/rest/v1/data/OECD.SDD.TPS,DSD_PRICES@DF_PRICES_ALL "
        "(consultado el 2026-12-08)."
    )
    assert len(out["indicators"]) == 12  # 2 datasets x 6 paises
    por_id = {i["id"]: i for i in out["indicators"]}
    assert por_id["oecd_paro_esp"]["valor"] == 10.3
    assert por_id["oecd_paro_esp"]["periodo"] == "2026-10"
    assert por_id["oecd_paro_esp"]["territorio"] == "España"
    assert por_id["oecd_paro_gbr"]["periodo"] == "2026-08"  # cada pais publica a su ritmo
    assert por_id["oecd_ipc_esp"]["valor"] == 2.924468
    assert por_id["oecd_ipc_esp"]["periodo"] == "2025-12"
    assert por_id["oecd_ipc_esp"]["estado"] == "desfasado"  # 12 meses: umbral 6
    assert por_id["oecd_ipc_usa"]["valor"] == 3.677011
    assert por_id["oecd_ipc_usa"]["periodo"] == "2026-11"
    assert por_id["oecd_ipc_usa"]["unidad"] == "% interanual"


def test_pais_sin_datos_es_sin_datos_no_cero():
    payload = json.loads(UNE)
    dims = payload["data"]["structures"][0]["dimensions"]["observation"]
    vals = [[v["id"] for v in d.get("values", [])] for d in dims]
    names = [d["id"] for d in dims]
    for key, obs in payload["data"]["dataSets"][0]["observations"].items():
        idx = [int(x) for x in key.split(":")]
        if dict(zip(names, [vals[i][j] for i, j in enumerate(idx)]))["REF_AREA"] == "ESP":
            obs[0] = None

    async def handler(request: httpx.Request) -> httpx.Response:
        if "DF_IALFS_UNE_M" in str(request.url):
            return httpx.Response(200, json=payload)
        if "DF_PRICES_ALL" in str(request.url):
            return httpx.Response(200, text=CPI)
        raise AssertionError(str(request.url))

    out = asyncio.run(svc.get_oecd_indicators(client=_client(handler), today=TODAY))
    por_id = {i["id"]: i for i in out["indicators"]}
    assert por_id["oecd_paro_esp"]["estado"] == "sin_datos"
    assert por_id["oecd_paro_esp"]["valor"] is None
    assert out["status"] == "partial"


def test_umbral_de_desfase_en_el_borde_meses_literales():
    row_ok = conn.OecdRow(iso3="ESP", period="2026-06", value=1.0)  # 6 meses: aun ok
    row_viejo = conn.OecdRow(iso3="ESP", period="2026-05", value=1.0)  # 7 meses: viejo
    assert svc.build_indicator(svc.PARO, "ESP", "España", row_ok, TODAY)["estado"] == "ok"
    viejo = svc.build_indicator(svc.PARO, "ESP", "España", row_viejo, TODAY)
    assert viejo["estado"] == "desfasado"
    assert "2026-05" in viejo["aviso"]


def test_status_desfasado_cuando_todo_esta_desfasado():
    out = asyncio.run(
        svc.get_oecd_indicators(
            client=_client(lambda r: httpx.Response(200, text=UNE)), today=date(2027, 12, 8)
        )
    )
    assert all(i["estado"] == "desfasado" for i in out["indicators"])
    assert out["status"] == "desfasado"


def test_servicio_api_caida_es_unavailable_con_cita_y_sin_cifra():
    out = asyncio.run(
        svc.get_oecd_indicators(client=_client(lambda r: httpx.Response(503, text="x")), today=TODAY)
    )
    assert out["status"] == "unavailable"
    assert out["atribucion"].startswith("OECD (2026)")
    assert all(i["estado"] == "no_disponible" and i["valor"] is None for i in out["indicators"])


def test_cache_segundos_literales():
    calls = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(200, text=UNE)

    reloj = [1000.0]
    client = _client(handler)
    asyncio.run(svc.get_oecd_indicators(client=client, today=TODAY, monotonic=lambda: reloj[0]))
    assert len(calls) == 2  # una llamada por dataset (paro + IPC)
    reloj[0] += 86399
    asyncio.run(svc.get_oecd_indicators(client=client, today=TODAY, monotonic=lambda: reloj[0]))
    assert len(calls) == 2
    reloj[0] += 2
    asyncio.run(svc.get_oecd_indicators(client=client, today=TODAY, monotonic=lambda: reloj[0]))
    assert len(calls) == 4


def test_ruta_oecd_devuelve_el_resultado_del_servicio(monkeypatch):
    from main import app

    esperado = {"status": "ok", "atribucion": "x", "indicators": []}

    async def fake(*_a, **_k):
        return esperado

    monkeypatch.setattr(svc, "get_oecd_indicators", fake)
    resp = TestClient(app).get("/api/macro-calendar/oecd")
    assert resp.status_code == 200
    assert resp.json() == esperado


def test_source_row_lista_para_el_registro_unico():
    out = asyncio.run(svc.get_oecd_indicators(client=_client_all(), today=TODAY))
    fila = svc.source_row(out)
    assert fila["id"] == "oecd"
    assert fila["periodo"] == "2026-11"
    assert fila["actualizado"] == "2026-11"
    assert fila["estado"] == "desfasado"  # hay paises desfasados en el IPC
    assert "OCDE" in fila["licencia"]


def test_parse_sin_ref_area_es_error():
    # Si la estructura no trae REF_AREA/TIME_PERIOD no hay forma de atribuir
    # el dato: es error, no se adivina.
    payload = json.loads(UNE)
    dims = payload["data"]["structures"][0]["dimensions"]["observation"]
    dims[0]["id"] = "PAIS"
    with pytest.raises(OecdError):
        conn.parse_observations(payload)


def test_ultimo_es_el_maximo_aunque_lleguen_en_orden_inverso():
    # O6: el ultimo periodo es el maximo aunque la API devuelva las filas
    # en orden inverso; no vale quedarse con la ultima fila recibida.
    # El maximo NO es ni la primera ni la ultima fila.
    rows = [
        conn.OecdRow(iso3="ESP", period="2026-09", value=10.4),
        conn.OecdRow(iso3="ESP", period="2026-11", value=10.2),
        conn.OecdRow(iso3="ESP", period="2026-10", value=10.3),
    ]
    row = svc._ultimo_no_nulo(rows, "ESP")
    assert row is not None and row.period == "2026-11" and row.value == 10.2


def test_cita_usa_el_anio_y_la_fecha_de_consulta():
    # O22: el anio de la cita sale de la fecha de consulta, no es fijo.
    c = svc.cita(date(2027, 3, 5))
    assert c.startswith("OECD (2027), ")
    assert "(consultado el 2027-03-05)." in c


def test_todos_sin_datos_es_unavailable():
    # O28: si ningun pais tiene dato, el status es unavailable.
    payload = json.loads(UNE)
    for obs in payload["data"]["dataSets"][0]["observations"].values():
        obs[0] = None
    out = asyncio.run(
        svc.get_oecd_indicators(client=_client(lambda r: httpx.Response(200, json=payload)), today=TODAY)
    )
    assert out["status"] == "unavailable"
    assert all(i["estado"] == "sin_datos" and i["valor"] is None for i in out["indicators"])


def test_observacion_sin_valor_es_none_nunca_cero():
    # O31: una observacion sin valor se propaga como None, nunca como 0.
    payload = json.loads(UNE)
    observations = payload["data"]["dataSets"][0]["observations"]
    key = next(iter(observations))
    observations[key][0] = None
    rows = conn.parse_observations(payload)
    nulas = [r for r in rows if r.value is None]
    assert len(nulas) == 1
    assert all(r.value != 0 for r in rows)
    ind = svc.build_indicator(svc.PARO, nulas[0].iso3, "X", svc._ultimo_no_nulo(rows, nulas[0].iso3), TODAY)
    assert ind["valor"] is None or ind["valor"] != 0


def test_observaciones_como_lista_vacia_es_error():
    # O31: observations como lista (vacia o no) no es formato valido: OecdError.
    payload = json.loads(UNE)
    payload["data"]["dataSets"][0]["observations"] = []
    with pytest.raises(OecdError):
        conn.parse_observations(payload)


def test_observacion_individual_vacia_es_error():
    # O31: UNA observacion vacia ({"0:0:...": []}) es formato invalido: OecdError.
    payload = json.loads(UNE)
    observations = payload["data"]["dataSets"][0]["observations"]
    key = next(iter(observations))
    observations[key] = []
    with pytest.raises(OecdError):
        conn.parse_observations(payload)
