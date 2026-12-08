"""Curva del Tesoro EE. UU. (CSV diario): fixture REAL capturado el 2026-12-08."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.services import treasury_macro_service as svc
from app.services.connectors import treasury_csv as conn
from app.services.connectors.treasury_csv import TreasuryClient, TreasuryError, parse_curve
from app.services.data_source_health import get_data_source_registry

FX = Path(__file__).parent / "fixtures" / "treasury_2026_12_08"
TODAY = date(2026, 12, 8)
CSV_REAL = (FX / "daily_treasury_yield_curve_2026.csv").read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def _limpia_cache():
    svc.clear_cache()
    yield
    svc.clear_cache()


def _client(handler):
    return TreasuryClient(client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def row():
    return parse_curve(CSV_REAL, svc.TENORS)


def test_parse_fixture_real_tesoro_2026():
    r = row()
    assert r is not None
    assert r.record_date == date(2026, 12, 7)
    # Valores publicados el 07/12/2026, sin redondear [medido en el CSV oficial].
    assert r.values["10 Yr"] == 5.01
    assert r.values["2 Yr"] == 4.79
    assert r.values["3 Mo"] == 4.37
    assert r.values["30 Yr"] == 5.37


def test_parse_no_asume_orden_descendente():
    # El CSV viene descendente, pero el parseo toma la fecha maxima: si la
    # fuente reordena filas, el dato mas reciente sigue ganando.
    lineas = CSV_REAL.splitlines()
    reordenado = "\n".join([lineas[0]] + list(reversed(lineas[1:])))
    r = parse_curve(reordenado, svc.TENORS)
    assert r is not None
    assert r.record_date == date(2026, 12, 7)


def test_parse_celda_vacia_es_none_nunca_cero():
    csv_in = 'Date,"3 Mo","2 Yr","10 Yr","30 Yr"\n12/07/2026,4.37,,5.01,5.37\n'
    r = parse_curve(csv_in, svc.TENORS)
    assert r is not None
    assert r.values["2 Yr"] is None


def test_parse_cero_publicado_se_conserva_como_cero():
    csv_in = 'Date,"3 Mo","2 Yr","10 Yr","30 Yr"\n12/07/2026,0.0,4.79,5.01,5.37\n'
    r = parse_curve(csv_in, svc.TENORS)
    assert r is not None
    assert r.values["3 Mo"] == 0.0


def test_parse_valor_no_numerico_es_error_no_se_traga():
    csv_in = 'Date,"3 Mo","2 Yr","10 Yr","30 Yr"\n12/07/2026,N/A,4.79,5.01,5.37\n'
    with pytest.raises(TreasuryError):
        parse_curve(csv_in, svc.TENORS)


def test_parse_plazo_ausente_en_cabecera_es_error():
    csv_in = 'Date,"2 Yr","10 Yr","30 Yr"\n12/07/2026,4.79,5.01,5.37\n'
    with pytest.raises(TreasuryError, match="3 Mo"):
        parse_curve(csv_in, svc.TENORS)


def test_parse_cabecera_sin_date_es_error():
    with pytest.raises(TreasuryError):
        parse_curve("Fecha,10 Yr\n12/07/2026,5.01\n", svc.TENORS)


def test_parse_ano_sin_filas_devuelve_none():
    csv_in = 'Date,"3 Mo","2 Yr","10 Yr","30 Yr"\n'
    assert parse_curve(csv_in, svc.TENORS) is None


def test_parse_filas_cortas_o_fecha_ilegible_se_ignoran():
    csv_in = (
        'Date,"3 Mo","2 Yr","10 Yr","30 Yr"\n'
        "12/07/2026,4.37,4.79\n"  # corta
        "no-es-fecha,4.37,4.79,5.01,5.37\n"  # fecha ilegible
        "12/06/2026,4.30,4.70,4.99,5.30\n"
    )
    r = parse_curve(csv_in, svc.TENORS)
    assert r is not None
    assert r.record_date == date(2026, 12, 6)
    assert r.values["10 Yr"] == 4.99


def test_indicador_ok_con_fuente_periodo_y_fecha():
    r = row()
    assert r is not None
    ind = svc.build_indicator(svc.SPECS[2], r, TODAY)
    assert ind["estado"] == "ok"
    assert ind["valor"] == 5.01
    assert ind["fuente"] == "US Department of the Treasury"
    assert ind["periodo"] == "2026-12-07"
    assert ind["actualizado"] == "2026-12-07"
    assert ind["aviso"] is None


def test_valor_ausente_es_sin_datos_no_un_numero_viejo():
    r = row()
    assert r is not None
    hueco = conn.YieldCurveRow(record_date=r.record_date, values={**r.values, "10 Yr": None})
    ind = svc.build_indicator(svc.SPECS[2], hueco, TODAY)
    assert ind["estado"] == "sin_datos"
    assert ind["valor"] is None
    assert ind["aviso"]


def test_umbral_de_desfase_en_el_borde_dias_literales():
    r = row()
    assert r is not None
    ok = svc.build_indicator(svc.SPECS[2], r, r.record_date + timedelta(days=7))
    assert ok["estado"] == "ok"
    viejo = svc.build_indicator(svc.SPECS[2], r, r.record_date + timedelta(days=8))
    assert viejo["estado"] == "desfasado"
    assert "2026-12-07" in viejo["aviso"]


def test_conector_pide_exactamente_la_url_declarada():
    seen = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["ua"] = request.headers["user-agent"]
        return httpx.Response(200, text=CSV_REAL)

    asyncio.run(_client(handler).latest_curve(2026, svc.TENORS))
    assert seen["url"] == (
        "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
        "daily-treasury-rates.csv/2026/all?type=daily_treasury_yield_curve"
        "&field_tdr_date_value=2026&page&_format=csv"
    )
    assert seen["ua"] == "GerarAI-macro/1.0"
    assert "@" not in seen["ua"]


def test_conector_no_200_es_error_aunque_el_cuerpo_sea_csv():
    reg = get_data_source_registry()
    reg.get_status(conn.REGISTRY_KEY).record_success(1.0)
    before = reg.get_status(conn.REGISTRY_KEY).consecutive_failures
    with pytest.raises(TreasuryError):
        asyncio.run(_client(lambda r: httpx.Response(404, text=CSV_REAL)).latest_curve(2026, svc.TENORS))
    assert reg.get_status(conn.REGISTRY_KEY).consecutive_failures == before + 1
    reg.get_status(conn.REGISTRY_KEY).record_success(1.0)


def test_conector_html_de_challenge_es_error_no_dato():
    with pytest.raises(TreasuryError):
        asyncio.run(
            _client(lambda r: httpx.Response(200, text="<html>cloudflare</html>")).latest_curve(
                2026, svc.TENORS
            )
        )


def test_conector_ok_registra_exito_en_el_registro():
    reg = get_data_source_registry()
    reg.get_status(conn.REGISTRY_KEY).record_failure("fallo previo de prueba")
    asyncio.run(_client(lambda r: httpx.Response(200, text=CSV_REAL)).latest_curve(2026, svc.TENORS))
    assert reg.get_status(conn.REGISTRY_KEY).consecutive_failures == 0


def test_servicio_todo_ok_status_ok():
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=CSV_REAL)

    out = asyncio.run(svc.get_treasury_indicators(client=_client(handler), today=TODAY))
    assert out["status"] == "ok"
    assert len(out["indicators"]) == 4
    assert all(i["estado"] == "ok" for i in out["indicators"])


def test_servicio_csv_caido_es_unavailable_con_aviso_y_sin_cifra():
    out = asyncio.run(
        svc.get_treasury_indicators(client=_client(lambda r: httpx.Response(503, text="x")), today=TODAY)
    )
    assert out["status"] == "unavailable"
    assert all(i["estado"] == "no_disponible" and i["valor"] is None for i in out["indicators"])
    assert all(i["aviso"] for i in out["indicators"])


def test_servicio_ano_sin_datos_es_unavailable_sin_cifra():
    cabecera = CSV_REAL.splitlines()[0] + "\n"
    out = asyncio.run(
        svc.get_treasury_indicators(client=_client(lambda r: httpx.Response(200, text=cabecera)), today=TODAY)
    )
    assert out["status"] == "unavailable"
    assert all(i["valor"] is None for i in out["indicators"])


def test_cache_segundos_literales():
    calls = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(200, text=CSV_REAL)

    reloj = [1000.0]
    client = _client(handler)
    asyncio.run(svc.get_treasury_indicators(client=client, today=TODAY, monotonic=lambda: reloj[0]))
    reloj[0] += 3599  # dentro de la cache de 3600 s
    asyncio.run(svc.get_treasury_indicators(client=client, today=TODAY, monotonic=lambda: reloj[0]))
    assert len(calls) == 1
    reloj[0] += 2  # 3601 s desde la captura: expira
    asyncio.run(svc.get_treasury_indicators(client=client, today=TODAY, monotonic=lambda: reloj[0]))
    assert len(calls) == 2


def test_servicio_desfasado_no_es_status_ok():
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=CSV_REAL)

    out = asyncio.run(svc.get_treasury_indicators(client=_client(handler), today=TODAY + timedelta(days=30)))
    assert out["status"] != "ok"
    assert all(i["estado"] == "desfasado" for i in out["indicators"])


def test_ruta_treasury_devuelve_el_resultado_del_servicio(monkeypatch):
    from main import app

    esperado = {"status": "ok", "indicators": []}

    async def fake(*_a, **_k):
        return esperado

    monkeypatch.setattr(svc, "get_treasury_indicators", fake)
    resp = TestClient(app).get("/api/macro-calendar/treasury")
    assert resp.status_code == 200
    assert resp.json() == esperado


def test_source_row_lista_para_el_registro_unico():
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=CSV_REAL)

    out = asyncio.run(svc.get_treasury_indicators(client=_client(handler), today=TODAY))
    fila = svc.source_row(out)
    assert fila["id"] == "treasury"
    assert fila["fuente"] == "US Department of the Treasury"
    assert fila["periodo"] == "2026-12-07"
    assert fila["actualizado"] == "2026-12-07"
    assert fila["estado"] == "ok"
    assert "licencia" in fila and fila["licencia"]


def test_conector_3xx_con_cuerpo_csv_valido_es_error():
    # A3 T2: un no-200 que NO es 4xx/5xx (p. ej. 302) tampoco es un dato,
    # aunque el cuerpo sea un CSV valido. El estado se mira antes de parsear.
    with pytest.raises(TreasuryError):
        asyncio.run(
            _client(
                lambda r: httpx.Response(
                    302,
                    text=CSV_REAL,
                    headers={"location": "https://home.treasury.gov/login"},
                )
            ).latest_curve(2026, svc.TENORS)
        )


def test_conector_fallo_de_red_se_registra_en_salud():
    # A3 T13: un fallo de red (sin respuesta HTTP) tambien cuenta en el
    # registry; si no, el circuit breaker nunca se entera de la caida.
    reg = get_data_source_registry()
    reg.get_status(conn.REGISTRY_KEY).record_success(1.0)
    before = reg.get_status(conn.REGISTRY_KEY).consecutive_failures

    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("sin red", request=request)

    with pytest.raises(TreasuryError):
        asyncio.run(_client(handler).latest_curve(2026, svc.TENORS))
    assert reg.get_status(conn.REGISTRY_KEY).consecutive_failures == before + 1
    reg.get_status(conn.REGISTRY_KEY).record_success(1.0)


def test_parse_csv_con_bom_parsea_igual():
    # A3 T16: un BOM al inicio del CSV no rompe la cabecera ni el dato.
    r = parse_curve("\ufeff" + CSV_REAL, svc.TENORS)
    assert r is not None
    assert r.record_date == date(2026, 12, 7)
    assert r.values["10 Yr"] == 5.01
