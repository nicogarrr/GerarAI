"""Eurostat macro del area euro: fixtures REALES del 2026-12-07, veracidad y avisos."""

from __future__ import annotations

import asyncio
import json
from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.services import eurostat_macro_service as svc
from app.services.connectors import eurostat as conn
from app.services.connectors.eurostat import (
    EurostatClient,
    EurostatError,
    EurostatPoint,
    EurostatSeries,
    parse_jsonstat,
)
from app.services.data_source_health import get_data_source_registry

FX = Path(__file__).parent / "fixtures" / "eurostat_2026_12_07"
TODAY = date(2026, 12, 8)


def load(name: str) -> dict:
    return json.loads((FX / name).read_text(encoding="utf-8"))


def paro() -> EurostatSeries:
    return parse_jsonstat(load("une_rt_m_EA21.json"), dataset="une_rt_m", geo="EA21")


def pib() -> EurostatSeries:
    return parse_jsonstat(load("namq_10_gdp_EA21.json"), dataset="namq_10_gdp", geo="EA21")


def test_parse_paro_real_ultimo_periodo_y_valor():
    s = paro()
    assert [p.period for p in s.points][-2:] == ["2026-09", "2026-10"]
    assert s.points[-1] == EurostatPoint("2026-10", 6.6)
    assert s.updated.startswith("2026-12-02") and "21" in s.geo_label


def test_parse_pib_real_trimestral():
    assert pib().points[-1] == EurostatPoint("2026-Q3", 0.4)


def test_geo_ea_pedido_a_eurostat_responde_sin_ningun_geo_y_se_rechaza():
    # Fixture real: con geo=EA la dimension geo llega VACIA (size 0) y sin valores.
    j = load("une_rt_m_EA_vacio_2026.json")
    assert j["dimension"]["geo"]["category"]["index"] == {} and not j["value"]
    with pytest.raises(EurostatError):
        parse_jsonstat(j, dataset="une_rt_m", geo="EA")


def test_serie_sin_ningun_valor_es_sin_datos_no_un_numero_viejo():
    s = EurostatSeries(
        "une_rt_m",
        "EA21",
        "Área euro",
        None,
        [EurostatPoint("2026-09", None), EurostatPoint("2026-10", None)],
    )
    ind = svc.build_indicator(svc.SPECS[0], s, TODAY)
    assert (
        ind["estado"] == "sin_datos"
        and ind["valor"] is None
        and "No se muestra ninguna cifra" in ind["aviso"]
    )


def test_geo_pedido_ausente_en_la_respuesta_es_error():
    with pytest.raises(EurostatError):
        parse_jsonstat(load("une_rt_m_EA21.json"), dataset="une_rt_m", geo="EA20")


def test_varias_series_en_la_respuesta_es_error():
    j = load("une_rt_m_EA21.json")
    j["size"][0] = 2
    with pytest.raises(EurostatError):
        parse_jsonstat(j, dataset="une_rt_m", geo="EA21")


def test_formato_inesperado_es_error():
    with pytest.raises(EurostatError):
        parse_jsonstat({"id": []}, dataset="x", geo="EA21")


def test_indicador_paro_ok_con_fuente_periodo_y_fecha():
    ind = svc.build_indicator(svc.SPECS[0], paro(), TODAY)
    assert ind["estado"] == "ok" and ind["aviso"] is None
    assert (ind["valor"], ind["periodo"], ind["periodo_texto"]) == (6.6, "2026-10", "octubre de 2026")
    assert (ind["fuente"], ind["actualizado"]) == ("Eurostat", "2026-12-02")
    assert ind["fuente_url"].startswith("https://ec.europa.eu/eurostat/")


def test_indicador_pib_ok_texto_de_trimestre():
    ind = svc.build_indicator(svc.SPECS[1], pib(), TODAY)
    assert ind["estado"] == "ok" and ind["valor"] == 0.4 and ind["periodo_texto"] == "3.º trimestre de 2026"


@pytest.mark.parametrize(
    ("spec_idx", "period", "limit"),
    [(0, "2026-10", svc.MAX_AGE_DAYS_MONTHLY), (1, "2026-Q3", svc.MAX_AGE_DAYS_QUARTERLY)],
)
def test_umbral_de_desfase_en_el_borde(spec_idx, period, limit):
    spec = svc.SPECS[spec_idx]
    series = EurostatSeries("d", "EA21", "Área euro", None, [EurostatPoint(period, 1.0)])
    end = svc._period_end(period)
    from datetime import timedelta

    at_limit = svc.build_indicator(spec, series, end + timedelta(days=limit))
    over = svc.build_indicator(spec, series, end + timedelta(days=limit + 1))
    assert at_limit["estado"] == "ok"
    assert over["estado"] == "desfasado" and "desfasado" in over["aviso"] and over["valor"] == 1.0


def test_umbral_trimestral_mayor_que_mensual():
    assert svc.MAX_AGE_DAYS_QUARTERLY > svc.MAX_AGE_DAYS_MONTHLY


def test_ultimo_periodo_sin_valor_avisa_y_muestra_el_anterior_con_su_periodo():
    s = EurostatSeries(
        "d", "EA21", "Área euro", None, [EurostatPoint("2026-09", 6.5), EurostatPoint("2026-10", None)]
    )
    ind = svc.build_indicator(svc.SPECS[0], s, TODAY)
    assert ind["periodo"] == "2026-09" and ind["valor"] == 6.5
    assert "aún no publica octubre de 2026" in ind["aviso"]


def test_periodo_ilegible_es_desfasado_no_ok():
    s = EurostatSeries("d", "EA21", "x", None, [EurostatPoint("2026-W44", 1.0)])
    assert svc.build_indicator(svc.SPECS[0], s, TODAY)["estado"] == "desfasado"


def test_geo_fijado_por_serie_es_el_actual():
    assert [s.geo for s in svc.SPECS] == ["EA21", "EA21"]  # EA20/EA dejan de traer 2026


def _client(handler) -> EurostatClient:
    return EurostatClient(httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def test_conector_http_ok_registra_exito_y_pasa_los_filtros():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(dict(request.url.params))
        return httpx.Response(200, json=load("une_rt_m_EA21.json"))

    s = asyncio.run(_client(handler).series("une_rt_m", geo="EA21", since="2025-01", filters={"sex": "T"}))
    assert s.points[-1].value == 6.6
    assert seen["geo"] == "EA21" and seen["sinceTimePeriod"] == "2025-01" and seen["sex"] == "T"


def test_conector_413_asincrono_es_error_y_registra_fallo():
    reg = get_data_source_registry()
    reg.get_status(conn.REGISTRY_KEY).record_success(1.0)
    before = reg.get_status(conn.REGISTRY_KEY).consecutive_failures

    def handler(request):
        return httpx.Response(413, json={"error": [{"label": "ASYNCHRONOUS_RESPONSE"}]})

    with pytest.raises(EurostatError):
        asyncio.run(_client(handler).series("une_rt_m", geo="EA21", since="2025-01", filters={}))
    assert reg.get_status(conn.REGISTRY_KEY).consecutive_failures == before + 1
    reg.get_status(conn.REGISTRY_KEY).record_success(1.0)


def test_conector_no_json_es_error():
    with pytest.raises(EurostatError):
        asyncio.run(
            _client(lambda r: httpx.Response(200, text="<html>")).series(
                "d", geo="EA21", since="2025", filters={}
            )
        )


def test_servicio_todo_ok_status_ok():
    def handler(request: httpx.Request) -> httpx.Response:
        name = "une_rt_m_EA21.json" if "une_rt_m" in str(request.url) else "namq_10_gdp_EA21.json"
        return httpx.Response(200, json=load(name))

    out = asyncio.run(svc.get_eurostat_indicators(_client(handler), TODAY))
    assert out["status"] == "ok" and [i["id"] for i in out["indicators"]] == [
        "paro_area_euro",
        "pib_area_euro",
    ]


def test_servicio_un_dataset_caido_es_partial_con_aviso_y_sin_cifra():
    def handler(request: httpx.Request) -> httpx.Response:
        if "namq_10_gdp" in str(request.url):
            return httpx.Response(413, json={})
        return httpx.Response(200, json=load("une_rt_m_EA21.json"))

    out = asyncio.run(svc.get_eurostat_indicators(_client(handler), TODAY))
    pib_ind = out["indicators"][1]
    assert out["status"] == "partial"
    assert pib_ind["estado"] == "no_disponible" and pib_ind["valor"] is None and pib_ind["aviso"]


def test_servicio_todo_caido_es_unavailable():
    out = asyncio.run(svc.get_eurostat_indicators(_client(lambda r: httpx.Response(500, json={})), TODAY))
    assert out["status"] == "unavailable" and all(i["valor"] is None for i in out["indicators"])


def test_servicio_desfasado_no_es_status_ok():
    def handler(request: httpx.Request) -> httpx.Response:
        name = "une_rt_m_EA21.json" if "une_rt_m" in str(request.url) else "namq_10_gdp_EA21.json"
        return httpx.Response(200, json=load(name))

    out = asyncio.run(svc.get_eurostat_indicators(_client(handler), date(2027, 6, 1)))
    assert out["status"] == "partial" and {i["estado"] for i in out["indicators"]} == {"desfasado"}


def test_ruta_eurostat_devuelve_el_resultado_del_servicio(monkeypatch):
    from main import app

    async def fake(*_a, **_k):
        return {"status": "ok", "indicators": []}

    monkeypatch.setattr(svc, "get_eurostat_indicators", fake)
    r = TestClient(app).get("/api/macro-calendar/eurostat")
    assert r.status_code == 200 and r.json() == {"status": "ok", "indicators": []}
