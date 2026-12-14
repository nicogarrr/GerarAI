"""COT de la CFTC: fixture REAL del 2026-12-08 (informes 2026-12-01 y 2026-11-24)."""

from __future__ import annotations

import asyncio
import json
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.services import cot_macro_service as svc
from app.services.connectors import cot_cftc as conn
from app.services.connectors.cot_cftc import CotCftcClient, CotCftcError, CotRecord, parse_records
from app.services.data_source_health import get_data_source_registry

FX = Path(__file__).parent / "fixtures" / "cot_2026_12_08"
TODAY = date(2026, 12, 8)
SP500 = "13874+"


@pytest.fixture(autouse=True)
def _limpia_cache():
    svc.clear_cache()
    yield
    svc.clear_cache()


def load() -> list:
    return json.loads((FX / "ultimas_6.json").read_text(encoding="utf-8"))


def records() -> list[CotRecord]:
    return parse_records(load())


def de(code: str, recs: list[CotRecord] | None = None) -> list[CotRecord]:
    return [r for r in (recs if recs is not None else records()) if r.market_code == code]


def test_parse_fixture_real_ultimo_informe_sp500():
    r = de(SP500)[0]
    assert r.report_date == date(2026, 12, 1)
    assert (r.nc_long, r.nc_short, r.open_interest) == (282034, 305196, 2130421)
    assert r.market_name == "S&P 500 Consolidated - CHICAGO MERCANTILE EXCHANGE"


def test_parse_los_6_mercados_pedidos_estan():
    assert {r.market_code for r in records()} >= {s.code for s in svc.SPECS}


def test_respuesta_que_no_es_lista_es_error():
    with pytest.raises(CotCftcError):
        parse_records({"error": "x"})


def test_fila_sin_codigo_o_fecha_es_error():
    with pytest.raises(CotCftcError):
        parse_records([{"cftc_contract_market_code": "13874+"}])
    with pytest.raises(CotCftcError):
        parse_records([{"report_date_as_yyyy_mm_dd": "2026-12-01T00:00:00.000"}])


def test_fecha_ilegible_es_error():
    with pytest.raises(CotCftcError):
        parse_records([{"cftc_contract_market_code": "x", "report_date_as_yyyy_mm_dd": "ayer"}])


def test_parse_clave_numerica_ausente_es_none_nunca_cero():
    fila = {
        "report_date_as_yyyy_mm_dd": "2026-12-01T00:00:00.000",
        "cftc_contract_market_code": SP500,
        "market_and_exchange_names": "S&P 500 Consolidated - CHICAGO MERCANTILE EXCHANGE",
        "open_interest_all": "100",
        "noncomm_positions_long_all": "5",
    }
    r = parse_records([fila])[0]
    assert r.nc_short is None and r.nc_long == 5


def test_numero_no_entero_es_error_no_se_traga():
    with pytest.raises(CotCftcError):
        parse_records(
            [
                {
                    "cftc_contract_market_code": "x",
                    "report_date_as_yyyy_mm_dd": "2026-12-01T00:00:00.000",
                    "noncomm_positions_long_all": "muchisimos",
                }
            ]
        )


def test_valor_ausente_es_none_nunca_cero():
    recs = [
        CotRecord(SP500, "S&P 500 Consolidated - CME", date(2026, 12, 1), 100, 282034, None),
    ]
    ind = svc.build_indicator(svc.SPECS[0], recs, TODAY)
    assert ind["estado"] == "sin_datos" and ind["valor"] is None and ind["cortos"] is None
    assert ind["largos"] == 282034  # lo publicado se conserva; la neta no se inventa
    assert "No se muestra la neta" in ind["aviso"]


def test_cero_publicado_se_conserva_como_cero():
    recs = [CotRecord(SP500, "S&P 500 Consolidated - CME", date(2026, 12, 1), 100, 2141, 0)]
    ind = svc.build_indicator(svc.SPECS[0], recs, TODAY)
    assert ind["valor"] == 2141 and ind["estado"] == "ok"


def test_indicador_sp500_ok_con_neta_variacion_fuente_y_periodo():
    ind = svc.build_indicator(svc.SPECS[0], de(SP500), TODAY)
    assert ind["estado"] == "ok" and ind["aviso"] is None
    # Neta = largos menos cortos, los dos publicados: 282034 - 305196 = -23162.
    assert ind["valor"] == -23162
    # Variacion semanal: -23162 - (291171 - 324207) = -23162 + 33036 = 9874.
    assert ind["variacion_semanal"] == 9874
    assert (ind["periodo"], ind["periodo_texto"]) == ("2026-12-01", "1 de diciembre de 2026")
    assert (ind["fuente"], ind["territorio"]) == ("CFTC", "CHICAGO MERCANTILE EXCHANGE")
    assert ind["fuente_url"].startswith("https://www.cftc.gov/")
    assert (ind["largos"], ind["cortos"], ind["interes_abierto"]) == (282034, 305196, 2130421)


def test_semana_previa_sin_cortos_no_hay_variacion_pero_la_actual_si():
    recs = [
        CotRecord(SP500, "S&P 500 Consolidated - CME", date(2026, 12, 1), 100, 282034, 305196),
        CotRecord(SP500, "S&P 500 Consolidated - CME", date(2026, 11, 24), 100, 291171, None),
    ]
    ind = svc.build_indicator(svc.SPECS[0], recs, TODAY)
    assert ind["estado"] == "ok" and ind["valor"] == -23162 and ind["variacion_semanal"] is None


def test_sin_informe_anterior_no_hay_variacion():
    ind = svc.build_indicator(svc.SPECS[0], de(SP500)[:1], TODAY)
    assert ind["estado"] == "ok" and ind["variacion_semanal"] is None


def test_mercado_sin_filas_es_sin_datos_no_un_cero():
    ind = svc.build_indicator(svc.SPECS[0], [], TODAY)
    assert ind["estado"] == "sin_datos" and ind["valor"] is None and "No se muestra ninguna cifra" in ind["aviso"]


@pytest.mark.parametrize("raw", [True, 3.9, 3.0, "3.0", "-1", -1, "1_000", ""])
def test_no_coacciona_contratos_invalidos_a_enteros(raw):
    row = {**load()[0], "noncomm_positions_long_all": raw}
    with pytest.raises(CotCftcError):
        parse_records([row])


def test_variacion_ordena_periodos_y_no_cuenta_duplicados_identicos():
    actual, anterior, *_ = de(SP500)
    out = svc.build_indicator(svc.SPECS[0], [anterior, actual, actual], TODAY)
    assert (out["periodo"], out["variacion_semanal"]) == ("2026-12-01", 9874)


def test_no_publica_neta_de_fecha_futura_ni_de_periodo_contradictorio():
    from dataclasses import replace

    actual, *_ = de(SP500)
    for records in ([actual, replace(actual, nc_long=1)], [replace(actual, report_date=TODAY + timedelta(days=1))]):
        out = svc.build_indicator(svc.SPECS[0], records, TODAY)
        assert out["estado"] == "sin_datos" and out["valor"] is None and out["variacion_semanal"] is None


def test_no_reporta_como_semanal_un_salto_de_semana_ni_un_anterior_contradictorio():
    from dataclasses import replace

    actual, anterior, *_ = de(SP500)
    for records in ([actual, replace(anterior, report_date=anterior.report_date - timedelta(days=7))],
                    [actual, anterior, replace(anterior, nc_long=1)]):
        out = svc.build_indicator(svc.SPECS[0], records, TODAY)
        assert out["estado"] == "ok" and out["valor"] == -23162 and out["variacion_semanal"] is None


def test_umbral_de_desfase_en_el_borde_dias_literales():
    recs = [CotRecord(SP500, "S&P 500 Consolidated - CME", date(2026, 12, 1), 100, 5, 3)]
    assert svc.MAX_AGE_DAYS == 14
    at_limit = svc.build_indicator(svc.SPECS[0], recs, date(2026, 12, 1) + timedelta(days=14))
    over = svc.build_indicator(svc.SPECS[0], recs, date(2026, 12, 1) + timedelta(days=15))
    assert at_limit["estado"] == "ok"
    assert over["estado"] == "desfasado" and "desfasado" in over["aviso"] and over["valor"] == 2


def _client(handler) -> CotCftcClient:
    return CotCftcClient(httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def test_conector_pide_exactamente_los_parametros_declarados():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(dict(request.url.params))
        assert request.headers["user-agent"] == "GerarAI-macro/1.0"
        assert "@" not in request.headers["user-agent"]
        return httpx.Response(200, json=load())

    asyncio.run(_client(handler).latest(tuple(s.code for s in svc.SPECS)))
    assert seen == {
        "$select": conn._SELECT,
        "$where": "cftc_contract_market_code in('13874+','20974+','043602','088691','067651','099741')",
        "$order": "report_date_as_yyyy_mm_dd DESC",
        "$limit": "100",
    }


def test_conector_http_400_es_error_y_registra_fallo():
    reg = get_data_source_registry()
    reg.get_status(conn.REGISTRY_KEY).record_success(1.0)
    before = reg.get_status(conn.REGISTRY_KEY).consecutive_failures

    def handler(request):
        return httpx.Response(400, json={"message": "SoQL mal formado"})

    with pytest.raises(CotCftcError):
        asyncio.run(_client(handler).latest((SP500,)))
    assert reg.get_status(conn.REGISTRY_KEY).consecutive_failures == before + 1
    reg.get_status(conn.REGISTRY_KEY).record_success(1.0)


def test_conector_ok_registra_exito_en_el_registro():
    reg = get_data_source_registry()
    reg.get_status(conn.REGISTRY_KEY).record_failure("fallo previo de prueba")
    assert reg.get_status(conn.REGISTRY_KEY).consecutive_failures >= 1
    asyncio.run(_client(lambda r: httpx.Response(200, json=load())).latest((SP500,)))
    assert reg.get_status(conn.REGISTRY_KEY).consecutive_failures == 0


def test_conector_no_json_es_error():
    with pytest.raises(CotCftcError):
        asyncio.run(_client(lambda r: httpx.Response(200, text="<html>")).latest((SP500,)))


def test_servicio_todo_ok_status_ok_y_cada_mercado_con_su_fecha():
    out = asyncio.run(svc.get_cot_indicators(_client(lambda r: httpx.Response(200, json=load())), TODAY))
    assert out["status"] == "ok"
    assert [i["id"] for i in out["indicators"]] == [s.id for s in svc.SPECS]
    assert all(i["periodo"] == "2026-12-01" for i in out["indicators"])
    euro = next(i for i in out["indicators"] if i["id"] == "euro_dolar")
    assert euro["valor"] == 237157 - 332251 and euro["variacion_semanal"] == -95094 - (233159 - 356063)


def test_servicio_un_mercado_sin_filas_es_partial_con_aviso():
    filas = [f for f in load() if f["cftc_contract_market_code"] != "088691"]
    out = asyncio.run(svc.get_cot_indicators(_client(lambda r: httpx.Response(200, json=filas)), TODAY))
    oro = next(i for i in out["indicators"] if i["id"] == "oro")
    assert out["status"] == "partial"
    assert oro["estado"] == "sin_datos" and oro["valor"] is None and oro["aviso"]


def test_servicio_caido_es_unavailable_y_no_envenena_la_cache():
    caido = asyncio.run(svc.get_cot_indicators(_client(lambda r: httpx.Response(400, json={})), TODAY))
    assert caido["status"] == "unavailable"
    assert all(i["estado"] == "no_disponible" and i["valor"] is None for i in caido["indicators"])
    sano = asyncio.run(svc.get_cot_indicators(_client(lambda r: httpx.Response(200, json=load())), TODAY))
    assert sano["status"] == "ok"


def test_cache_corta_segundos_literales():
    llamadas = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        llamadas["n"] += 1
        return httpx.Response(200, json=load())

    reloj = {"t": 1000.0}
    client = _client(handler)
    asyncio.run(svc.get_cot_indicators(client, TODAY, monotonic=lambda: reloj["t"]))
    reloj["t"] += svc.CACHE_TTL_SECONDS - 1  # 21599 s: dentro de la cache
    asyncio.run(svc.get_cot_indicators(client, TODAY, monotonic=lambda: reloj["t"]))
    assert llamadas["n"] == 1
    reloj["t"] += 1  # 21600 s = 6 h: caducada
    asyncio.run(svc.get_cot_indicators(client, TODAY, monotonic=lambda: reloj["t"]))
    assert llamadas["n"] == 2
    assert svc.CACHE_TTL_SECONDS == 21600


def test_servicio_desfasado_no_es_status_ok():
    out = asyncio.run(
        svc.get_cot_indicators(_client(lambda r: httpx.Response(200, json=load())), date(2027, 1, 15))
    )
    assert out["status"] == "partial" and {i["estado"] for i in out["indicators"]} == {"desfasado"}


def test_ruta_cot_devuelve_el_resultado_del_servicio(monkeypatch):
    from main import app

    async def fake(*_a, **_k):
        return {"status": "ok", "indicators": []}

    monkeypatch.setattr(svc, "get_cot_indicators", fake)
    r = TestClient(app).get("/api/macro-calendar/cot")
    assert r.status_code == 200 and r.json() == {"status": "ok", "indicators": []}


def test_source_row_lista_para_el_registro_unico():
    out = asyncio.run(svc.get_cot_indicators(_client(lambda r: httpx.Response(200, json=load())), TODAY))
    row = svc.source_row(out)
    assert row["id"] == "cot_cftc" and row["fuente"] == "CFTC"
    assert row["periodo"] == "2026-12-01" and row["estado"] == "ok"
    assert "CFTC" in row["licencia"] and row["fuente_url"].startswith("https://www.cftc.gov/")
