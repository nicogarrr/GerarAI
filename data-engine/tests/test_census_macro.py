"""Census ACS 1-year (poblacion, ingresos, vivienda EE. UU.): fixtures REALES del 2026-12-08."""

from __future__ import annotations

import asyncio
import json
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.services import census_macro_service as svc
from app.services.connectors import census_acs as conn
from app.services.connectors.census_acs import CensusClient, CensusError, parse_acs, parse_dataset_modified
from app.services.data_source_health import get_data_source_registry

FX = Path(__file__).parent / "fixtures" / "census_2026_12_08"
TODAY = date(2026, 12, 8)
VARIABLES = tuple(s.variable for s in svc.SPECS)


@pytest.fixture(autouse=True)
def _limpia_cache():
    svc.clear_cache()
    yield
    svc.clear_cache()


def load(name: str):
    return json.loads((FX / name).read_text(encoding="utf-8"))


def row():
    return parse_acs(load("acs1_2025_us.json"), year="2025", variables=VARIABLES)


def test_parse_fixture_real_acs_2025():
    r = row()
    # Medido 2026-12-08: poblacion 341.784.859, ingreso mediano 84.780, vivienda 371.100.
    assert r.values["B01003_001E"] == 341784859.0
    assert r.values["B19013_001E"] == 84780.0
    assert r.values["B25077_001E"] == 371100.0


def test_parse_null_y_menos666_son_none_nunca_cero():
    payload = load("acs1_2025_us.json")
    payload[1][1] = None
    payload[1][2] = "-666666666"
    r = parse_acs(payload, year="2025", variables=VARIABLES)
    assert r.values["B01003_001E"] is None and r.values["B19013_001E"] is None
    assert r.values["B25077_001E"] == 371100.0


def test_parse_codigos_de_anotacion_negativos_son_none():
    # Reserva A2 de #7206: la ACS tiene varios codigos de anotacion negativos
    # (-222222222, -333333333, -555555555, -888888888, -999999999), no solo
    # -666666666. Poblacion, ingreso y vivienda no pueden ser negativos:
    # cualquier negativo es anotacion (None), nunca una cifra.
    for codigo in ("-222222222", "-333333333", "-555555555", "-888888888", "-999999999", "-666666666", "-1"):
        payload = load("acs1_2025_us.json")
        payload[1][1] = codigo
        assert parse_acs(payload, year="2025", variables=VARIABLES).values["B01003_001E"] is None, codigo


def test_parse_fila_con_columnas_de_mas_o_de_menos_es_error():
    payload = load("acs1_2025_us.json")
    payload[1] = payload[1][:-1]  # una columna de menos
    with pytest.raises(CensusError):
        parse_acs(payload, year="2025", variables=VARIABLES)
    payload = load("acs1_2025_us.json")
    payload[1] = payload[1] + ["extra"]  # una columna de mas
    with pytest.raises(CensusError):
        parse_acs(payload, year="2025", variables=VARIABLES)


def test_parse_cero_publicado_se_conserva_como_cero():
    payload = load("acs1_2025_us.json")
    payload[1][1] = "0"
    assert parse_acs(payload, year="2025", variables=VARIABLES).values["B01003_001E"] == 0.0


def test_parse_valor_no_numerico_es_error_no_se_traga():
    payload = load("acs1_2025_us.json")
    payload[1][1] = "muchisimo"
    with pytest.raises(CensusError):
        parse_acs(payload, year="2025", variables=VARIABLES)


def test_parse_variable_ausente_en_cabecera_es_error():
    with pytest.raises(CensusError):
        parse_acs(load("acs1_2025_us.json"), year="2025", variables=("B99999_999E",))


def test_parse_cabecera_sin_fila_de_datos_es_error():
    payload = load("acs1_2025_us.json")[:1]  # cabecera completa, sin fila
    with pytest.raises(CensusError):
        parse_acs(payload, year="2025", variables=VARIABLES)


def test_parse_formato_inesperado_es_error():
    with pytest.raises(CensusError):
        parse_acs({"Results": {}}, year="2025", variables=VARIABLES)
    with pytest.raises(CensusError):
        parse_acs([["NAME"]], year="2025", variables=VARIABLES)


def test_dataset_modified_del_catalogo():
    # Medido 2026-12-08: el catalogo del vintage 2025 dice modified 2026-03-19.
    assert parse_dataset_modified(load("acs1_2025_dataset.json")) == "2026-03-19"
    assert parse_dataset_modified({}) is None
    assert parse_dataset_modified({"dataset": [{"modified": "corto"}]}) is None


def test_indicador_ok_con_fuente_periodo_y_actualizado():
    ind = svc.build_indicator(svc.SPECS[0], row(), "2026-03-19", TODAY)
    assert ind["estado"] == "ok" and ind["aviso"] is None
    assert (ind["valor"], ind["periodo"], ind["periodo_texto"]) == (341784859.0, "2025", "Año 2025")
    assert (ind["fuente"], ind["actualizado"], ind["territorio"]) == ("US Census Bureau", "2026-03-19", "Estados Unidos")
    assert ind["fuente_url"].startswith("https://data.census.gov/")


def test_valor_ausente_es_sin_datos_no_un_numero_viejo():
    r = row()
    r = conn.AcsRow(year=r.year, values={**r.values, "B01003_001E": None})
    ind = svc.build_indicator(svc.SPECS[0], r, "2026-03-19", TODAY)
    assert ind["estado"] == "sin_datos" and ind["valor"] is None and "No se muestra ninguna cifra" in ind["aviso"]


def test_umbral_de_desfase_en_el_borde_dias_literales():
    assert svc.MAX_AGE_DAYS_ANNUAL == 560
    end = date(2025, 12, 31)
    at_limit = svc.build_indicator(svc.SPECS[0], row(), None, end + timedelta(days=560))
    over = svc.build_indicator(svc.SPECS[0], row(), None, end + timedelta(days=561))
    assert at_limit["estado"] == "ok"
    assert over["estado"] == "desfasado" and "desfasado" in over["aviso"]
    assert over["valor"] == 341784859.0


def _client(handler, key: str = "clave-de-prueba") -> CensusClient:
    return CensusClient(httpx.AsyncClient(transport=httpx.MockTransport(handler)), api_key=key)


def test_conector_pide_exactamente_los_parametros_declarados():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(dict(request.url.params))
        assert request.headers["user-agent"] == "GerarAI-macro/1.0"
        assert "@" not in request.headers["user-agent"]
        return httpx.Response(200, json=load("acs1_2025_us.json"))

    asyncio.run(_client(handler).acs("2025", VARIABLES))
    assert seen == {
        "get": "NAME,B01003_001E,B19013_001E,B25077_001E",
        "for": "us:1",
        "key": "clave-de-prueba",
    }


def test_conector_302_sin_clave_es_error_no_un_dato():
    # Medido 2026-12-08: sin clave el Census responde 302 a missing_key.html.
    reg = get_data_source_registry()
    reg.get_status(conn.REGISTRY_KEY).record_success(1.0)
    before = reg.get_status(conn.REGISTRY_KEY).consecutive_failures
    with pytest.raises(CensusError):
        # Aun con cuerpo JSON valido, un 302 jamas es un dato: el estado se mira antes de parsear.
        asyncio.run(_client(lambda r: httpx.Response(
            302, json=load("acs1_2025_us.json"),
            headers={"location": "https://api.census.gov/data/missing_key.html"},
        )).acs("2025", VARIABLES))
    assert reg.get_status(conn.REGISTRY_KEY).consecutive_failures == before + 1
    reg.get_status(conn.REGISTRY_KEY).record_success(1.0)


def test_conector_201_con_json_valido_es_error():
    # El estado se mira ANTES de parsear: un no-200 jamas es un dato, aunque el
    # cuerpo parsee (un 302 lo convierte raise_for_status; un 201 no).
    with pytest.raises(CensusError):
        asyncio.run(_client(lambda r: httpx.Response(201, json=load("acs1_2025_us.json"))).acs("2025", VARIABLES))


def test_conector_no_json_es_error():
    with pytest.raises(CensusError):
        asyncio.run(_client(lambda r: httpx.Response(200, text="<html>")).acs("2025", VARIABLES))


def test_conector_ok_registra_exito_en_el_registro():
    reg = get_data_source_registry()
    reg.get_status(conn.REGISTRY_KEY).record_failure("fallo previo de prueba")
    asyncio.run(_client(lambda r: httpx.Response(200, json=load("acs1_2025_us.json"))).acs("2025", VARIABLES))
    assert reg.get_status(conn.REGISTRY_KEY).consecutive_failures == 0


def test_dataset_modified_error_devuelve_none_no_rompe():
    client = _client(lambda r: httpx.Response(503, text="down"))
    assert asyncio.run(client.dataset_modified("2025")) is None


def _handler_ok(request: httpx.Request) -> httpx.Response:
    if request.url.path.endswith(".json"):
        return httpx.Response(200, json=load("acs1_2025_dataset.json"))
    return httpx.Response(200, json=load("acs1_2025_us.json"))


def test_servicio_todo_ok_status_ok_con_disclaimer():
    out = asyncio.run(svc.get_census_indicators(_client(_handler_ok), TODAY))
    assert out["status"] == "ok"
    assert [i["id"] for i in out["indicators"]] == [
        "poblacion_usa", "ingreso_mediano_hogar_usa", "valor_mediano_vivienda_usa",
    ]
    assert out["disclaimer"] == svc.DISCLAIMER_EN


def test_servicio_api_caida_es_unavailable_con_aviso_y_sin_cifra():
    out = asyncio.run(svc.get_census_indicators(_client(lambda r: httpx.Response(302)), TODAY))
    assert out["status"] == "unavailable"
    assert all(i["valor"] is None and i["estado"] == "no_disponible" for i in out["indicators"])
    assert "reason_code" not in out


def test_servicio_sin_cliente_y_sin_clave_no_disponible(monkeypatch):
    monkeypatch.delenv("CENSUS_API_KEY", raising=False)
    out = asyncio.run(svc.get_census_indicators(None, TODAY))
    assert out["status"] == "unavailable"
    assert out["reason_code"] == "source_not_configured"
    assert all(i["valor"] is None and i["estado"] == "no_disponible" for i in out["indicators"])
    assert all("Sin clave del Census" in i["aviso"] for i in out["indicators"])
    assert out["disclaimer"] == svc.DISCLAIMER_EN


def test_cache_segundos_literales():
    llamadas = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if not request.url.path.endswith(".json"):
            llamadas["n"] += 1
        return _handler_ok(request)

    reloj = {"t": 1000.0}
    asyncio.run(svc.get_census_indicators(_client(handler), TODAY, monotonic=lambda: reloj["t"]))
    n_tras_primera = llamadas["n"]
    reloj["t"] += svc.CACHE_TTL_SECONDS - 1  # 86399 s: dentro de la cache
    asyncio.run(svc.get_census_indicators(_client(handler), TODAY, monotonic=lambda: reloj["t"]))
    assert llamadas["n"] == n_tras_primera
    reloj["t"] += 1  # 86400 s = 24 h: caducada
    asyncio.run(svc.get_census_indicators(_client(handler), TODAY, monotonic=lambda: reloj["t"]))
    assert llamadas["n"] > n_tras_primera
    assert svc.CACHE_TTL_SECONDS == 86400


def test_servicio_desfasado_no_es_status_ok():
    out = asyncio.run(svc.get_census_indicators(_client(_handler_ok), date(2027, 8, 1)))
    assert out["status"] == "partial" and {i["estado"] for i in out["indicators"]} == {"desfasado"}


def test_ruta_census_devuelve_el_resultado_del_servicio(monkeypatch):
    from main import app

    async def fake(*_a, **_k):
        return {"status": "ok", "disclaimer": svc.DISCLAIMER_EN, "indicators": []}

    monkeypatch.setattr(svc, "get_census_indicators", fake)
    r = TestClient(app).get("/api/macro-calendar/census")
    assert r.status_code == 200 and r.json() == {"status": "ok", "disclaimer": svc.DISCLAIMER_EN, "indicators": []}


def test_source_row_lista_para_el_registro_unico():
    out = asyncio.run(svc.get_census_indicators(_client(_handler_ok), TODAY))
    row = svc.source_row(out)
    assert row["id"] == "census" and row["fuente"] == "US Census Bureau"
    assert row["periodo"] == "2025" and row["actualizado"] == "2026-03-19" and row["estado"] == "ok"
    assert "Census" in row["licencia"]
