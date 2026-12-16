"""BEA NIPA (PIB de EE. UU.): fixtures REALES capturados el 2026-12-08."""

from __future__ import annotations

import asyncio
import json
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.services import bea_macro_service as svc
from app.services.connectors import bea_nipa as conn
from app.services.connectors.bea_nipa import BeaClient, BeaError, BeaPoint, BeaSeries, parse_nipa
from app.services.data_source_health import get_data_source_registry

FX = Path(__file__).parent / "fixtures" / "bea_2026_12_08"
TODAY = date(2026, 12, 8)


@pytest.fixture(autouse=True)
def _limpia_cache():
    svc.clear_cache()
    yield
    svc.clear_cache()


def load(name: str) -> dict:
    return json.loads((FX / name).read_text(encoding="utf-8"))


def var() -> BeaSeries:
    return parse_nipa(load("t10101_q.json"), table="T10101", line="1", series="A191RL")


def nivel() -> BeaSeries:
    return parse_nipa(load("t10105_q.json"), table="T10105", line="1", series="A191RC")


def test_parse_fixture_real_variacion_pib():
    s = var()
    assert s.points[-1] == BeaPoint("2026Q3", 4.3) and s.points[-2] == BeaPoint("2026Q2", 2.2)
    assert s.revised == "November 25, 2026"


def test_parse_solo_la_linea_y_serie_pedidas():
    # El fixture trae otras lineas (LineNumber se ignora en la peticion): no deben entrar.
    s = var()
    assert all(isinstance(p, BeaPoint) for p in s.points) and len(s.points) == 11
    assert [p.period for p in s.points][:2] == ["2024Q1", "2024Q2"]


def test_parse_nivel_con_comas_de_miles():
    assert nivel().points[-1] == BeaPoint("2026Q3", 33056203.0)


def test_valor_na_es_none_nunca_cero():
    j = load("t10101_q.json")
    for row in j["BEAAPI"]["Results"]["Data"]:
        if row.get("LineNumber") == "1" and row.get("SeriesCode") == "A191RL" and row["TimePeriod"] == "2026Q3":
            row["DataValue"] = "(NA)"
    s = parse_nipa(j, table="T10101", line="1", series="A191RL")
    assert s.points[-1] == BeaPoint("2026Q3", None)


def test_cero_publicado_se_conserva_como_cero():
    j = load("t10101_q.json")
    for row in j["BEAAPI"]["Results"]["Data"]:
        if row.get("LineNumber") == "1" and row.get("SeriesCode") == "A191RL" and row["TimePeriod"] == "2026Q3":
            row["DataValue"] = "0.0"
    assert parse_nipa(j, table="T10101", line="1", series="A191RL").points[-1] == BeaPoint("2026Q3", 0.0)


def test_valor_no_numerico_es_error_no_se_traga():
    j = load("t10101_q.json")
    for row in j["BEAAPI"]["Results"]["Data"]:
        if row.get("LineNumber") == "1" and row.get("SeriesCode") == "A191RL" and row["TimePeriod"] == "2026Q3":
            row["DataValue"] = "muchisimo"
    with pytest.raises(BeaError):
        parse_nipa(j, table="T10101", line="1", series="A191RL")


def test_nodo_error_de_la_api_es_error():
    with pytest.raises(BeaError):
        parse_nipa({"BEAAPI": {"Results": {"Error": {"APIErrorDescription": "bad key"}}}},
                   table="T10101", line="1", series="A191RL")


def test_formato_inesperado_es_error():
    with pytest.raises(BeaError):
        parse_nipa({"Results": {}}, table="T10101", line="1", series="A191RL")


def test_indicador_var_ok_con_fuente_periodo_y_revision():
    ind = svc.build_indicator(svc.SPECS[0], var(), TODAY)
    assert ind["estado"] == "ok" and ind["aviso"] is None
    assert (ind["valor"], ind["periodo"], ind["periodo_texto"]) == (4.3, "2026-Q3", "3.º trimestre de 2026")
    assert (ind["fuente"], ind["actualizado"], ind["territorio"]) == ("BEA", "2026-11-25", "Estados Unidos")
    assert ind["fuente_url"].startswith("https://apps.bea.gov/")


def test_indicador_nivel_ok_valor_en_millones():
    ind = svc.build_indicator(svc.SPECS[1], nivel(), TODAY)
    assert ind["estado"] == "ok" and ind["valor"] == 33056203.0 and "millones" in ind["unidad"]


def test_revision_ilegible_es_none_no_inventada():
    s = BeaSeries("T10101", "1", "A191RL", "la semana pasada", [BeaPoint("2026Q3", 4.3)])
    assert svc.build_indicator(svc.SPECS[0], s, TODAY)["actualizado"] is None


def test_serie_vacia_es_sin_datos_no_un_numero_viejo():
    s = BeaSeries("T10101", "1", "A191RL", None, [])
    ind = svc.build_indicator(svc.SPECS[0], s, TODAY)
    assert ind["estado"] == "sin_datos" and ind["valor"] is None and "No se muestra ninguna cifra" in ind["aviso"]


def test_umbral_de_desfase_en_el_borde_dias_literales():
    assert svc.MAX_AGE_DAYS_QUARTERLY == 160
    s = BeaSeries("T10101", "1", "A191RL", None, [BeaPoint("2026Q3", 4.3)])
    end = svc._period_end("2026Q3")
    at_limit = svc.build_indicator(svc.SPECS[0], s, end + timedelta(days=160))
    over = svc.build_indicator(svc.SPECS[0], s, end + timedelta(days=161))
    assert at_limit["estado"] == "ok"
    assert over["estado"] == "desfasado" and "desfasado" in over["aviso"] and over["valor"] == 4.3


def test_ultimo_periodo_sin_valor_avisa_y_muestra_el_anterior():
    s = BeaSeries("T10101", "1", "A191RL", None, [BeaPoint("2026Q2", 2.2), BeaPoint("2026Q3", None)])
    ind = svc.build_indicator(svc.SPECS[0], s, TODAY)
    assert ind["valor"] == 2.2 and "aún no publica 3.º trimestre de 2026" in ind["aviso"]


def _client(handler, key: str = "clave-de-prueba") -> BeaClient:
    return BeaClient(httpx.AsyncClient(transport=httpx.MockTransport(handler)), api_key=key)


def test_conector_pide_exactamente_los_parametros_declarados():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(dict(request.url.params))
        assert request.headers["user-agent"] == "GerarAI-macro/1.0"
        assert "@" not in request.headers["user-agent"]
        return httpx.Response(200, json=load("t10101_q.json"))

    asyncio.run(_client(handler).nipa("T10101", line="1", series="A191RL", frequency="Q", years="2024,2025,2026"))
    # LineNumber NO se pide: la API lo ignora (medido 2026-12-08) y la serie se fija en cliente.
    assert seen == {
        "UserID": "clave-de-prueba",
        "method": "GetData",
        "datasetname": "NIPA",
        "TableName": "T10101",
        "Frequency": "Q",
        "Year": "2024,2025,2026",
        "ResultFormat": "JSON",
    }


def test_conector_cuerpo_vacio_es_error_sin_clave():
    # Medido 2026-12-08: sin clave valida responde HTTP 200 con cuerpo vacio.
    reg = get_data_source_registry()
    reg.get_status(conn.REGISTRY_KEY).record_success(1.0)
    before = reg.get_status(conn.REGISTRY_KEY).consecutive_failures
    with pytest.raises(BeaError):
        asyncio.run(_client(lambda r: httpx.Response(200, content=b"")).nipa(
            "T10101", line="1", series="A191RL", frequency="Q", years="2026"
        ))
    assert reg.get_status(conn.REGISTRY_KEY).consecutive_failures == before + 1
    reg.get_status(conn.REGISTRY_KEY).record_success(1.0)


def test_conector_no_json_es_error():
    with pytest.raises(BeaError):
        asyncio.run(_client(lambda r: httpx.Response(200, text="<html>")).nipa(
            "T10101", line="1", series="A191RL", frequency="Q", years="2026"
        ))


def test_conector_ok_registra_exito_en_el_registro():
    reg = get_data_source_registry()
    reg.get_status(conn.REGISTRY_KEY).record_failure("fallo previo de prueba")
    asyncio.run(_client(lambda r: httpx.Response(200, json=load("t10101_q.json"))).nipa(
        "T10101", line="1", series="A191RL", frequency="Q", years="2026"
    ))
    assert reg.get_status(conn.REGISTRY_KEY).consecutive_failures == 0


def test_servicio_todo_ok_status_ok():
    def handler(request: httpx.Request) -> httpx.Response:
        name = "t10101_q.json" if request.url.params["TableName"] == "T10101" else "t10105_q.json"
        return httpx.Response(200, json=load(name))

    out = asyncio.run(svc.get_bea_indicators(_client(handler), TODAY))
    assert out["status"] == "ok" and [i["id"] for i in out["indicators"]] == ["pib_usa_var", "pib_usa_nivel"]


def test_servicio_una_tabla_caida_es_partial_con_aviso_y_sin_cifra():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params["TableName"] == "T10105":
            return httpx.Response(200, content=b"")
        return httpx.Response(200, json=load("t10101_q.json"))

    out = asyncio.run(svc.get_bea_indicators(_client(handler), TODAY))
    nivel_ind = out["indicators"][1]
    assert out["status"] == "partial"
    assert nivel_ind["estado"] == "no_disponible" and nivel_ind["valor"] is None and nivel_ind["aviso"]


def test_servicio_con_clave_vacia_la_api_responde_vacio_y_es_unavailable():
    # Sin clave la BEA responde 200 con cuerpo vacio (medido 2026-12-08): cada
    # indicador queda no_disponible, nunca con una cifra inventada.
    out = asyncio.run(
        svc.get_bea_indicators(_client(lambda r: httpx.Response(200, content=b"")), TODAY)
    )
    assert out["status"] == "unavailable" and all(i["valor"] is None for i in out["indicators"])
    assert "reason_code" not in out


def test_servicio_sin_cliente_y_sin_clave_no_disponible(monkeypatch):
    monkeypatch.delenv("BEA_API_KEY", raising=False)
    out = asyncio.run(svc.get_bea_indicators(None, TODAY))
    assert out["status"] == "unavailable"
    assert out["reason_code"] == "source_not_configured"
    assert all(i["valor"] is None and i["estado"] == "no_disponible" for i in out["indicators"])
    assert all("Sin clave de la BEA" in i["aviso"] for i in out["indicators"])


def test_cache_corta_segundos_literales():
    llamadas = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        llamadas["n"] += 1
        return httpx.Response(200, json=load("t10101_q.json"))

    reloj = {"t": 1000.0}

    async def dos_veces(t):
        return await svc.get_bea_indicators(_client(handler), TODAY, monotonic=lambda: t)

    asyncio.run(dos_veces(reloj["t"]))
    n_tras_primera = llamadas["n"]
    reloj["t"] += svc.CACHE_TTL_SECONDS - 1  # 21599 s: dentro de la cache
    asyncio.run(dos_veces(reloj["t"]))
    assert llamadas["n"] == n_tras_primera
    reloj["t"] += 1  # 21600 s = 6 h: caducada
    asyncio.run(dos_veces(reloj["t"]))
    assert llamadas["n"] > n_tras_primera
    assert svc.CACHE_TTL_SECONDS == 21600


def test_servicio_desfasado_no_es_status_ok():
    def handler(request: httpx.Request) -> httpx.Response:
        name = "t10101_q.json" if request.url.params["TableName"] == "T10101" else "t10105_q.json"
        return httpx.Response(200, json=load(name))

    out = asyncio.run(svc.get_bea_indicators(_client(handler), date(2027, 6, 1)))
    assert out["status"] == "partial" and {i["estado"] for i in out["indicators"]} == {"desfasado"}


def test_ruta_bea_devuelve_el_resultado_del_servicio(monkeypatch):
    from main import app

    async def fake(*_a, **_k):
        return {"status": "ok", "indicators": []}

    monkeypatch.setattr(svc, "get_bea_indicators", fake)
    r = TestClient(app).get("/api/macro-calendar/bea")
    assert r.status_code == 200 and r.json() == {"status": "ok", "indicators": []}


def test_source_row_lista_para_el_registro_unico():
    def handler(request: httpx.Request) -> httpx.Response:
        name = "t10101_q.json" if request.url.params["TableName"] == "T10101" else "t10105_q.json"
        return httpx.Response(200, json=load(name))

    out = asyncio.run(svc.get_bea_indicators(_client(handler), TODAY))
    row = svc.source_row(out)
    assert row["id"] == "bea" and row["fuente"] == "BEA"
    assert row["periodo"] == "2026-Q3" and row["actualizado"] == "2026-11-25" and row["estado"] == "ok"
    assert "BEA" in row["licencia"]


def test_future_period_does_not_replace_latest_completed_period():
    s = BeaSeries("T10101", "1", "A191RL", None,
                  [BeaPoint("2026Q3", 0.0), BeaPoint("2026Q4", 5.0)])
    ind = svc.build_indicator(svc.SPECS[0], s, TODAY)
    assert (ind["estado"], ind["periodo"], ind["valor"]) == ("ok", "2026-Q3", 0.0)
    assert "4.º trimestre de 2026" in ind["aviso"]


def test_future_only_series_is_unavailable_until_period_end():
    s = BeaSeries("T10101", "1", "A191RL", None, [BeaPoint("2026Q4", 5.0)])
    ind = svc.build_indicator(svc.SPECS[0], s, TODAY)
    assert (ind["estado"], ind["periodo"], ind["valor"]) == ("sin_datos", None, None)
    assert "fecha de corte" in ind["aviso"]
    assert svc.build_indicator(svc.SPECS[0], s, date(2026, 12, 31))["valor"] == 5.0
