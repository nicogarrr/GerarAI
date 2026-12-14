"""Eurostat macro área euro + España: fixtures REALES del 2026-12-07, veracidad y avisos."""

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


@pytest.fixture(autouse=True)
def _limpia_cache():
    svc.clear_cache()
    yield
    svc.clear_cache()


def load(name: str) -> dict:
    return json.loads((FX / name).read_text(encoding="utf-8"))


def payload_para(dataset: str, geo: str) -> dict:
    """Fixture real EA21; para ES solo se cambia la dimensión geo.

    Los valores siguen siendo los del área euro: el test comprueba
    cableado/procedencia de la serie española, nunca que esa cifra sea
    la de España.
    """
    j = load("une_rt_m_EA21.json" if dataset == "une_rt_m" else "namq_10_gdp_EA21.json")
    if geo != "EA21":
        cat = j["dimension"]["geo"]["category"]
        cat["index"] = {geo: 0}
        cat["label"] = {geo: "Spain" if geo == "ES" else geo}
    return j


def handler_por_geo(request: httpx.Request) -> httpx.Response:
    dataset = request.url.path.rsplit("/", 1)[-1]
    return httpx.Response(200, json=payload_para(dataset, request.url.params["geo"]))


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
    ind = svc.build_indicator(svc.SPECS[2], pib(), TODAY)
    assert ind["estado"] == "ok" and ind["valor"] == 0.4 and ind["periodo_texto"] == "3.º trimestre de 2026"


@pytest.mark.parametrize(
    ("spec_idx", "period", "limit"),
    [(0, "2026-10", svc.MAX_AGE_DAYS_MONTHLY), (2, "2026-Q3", svc.MAX_AGE_DAYS_QUARTERLY)],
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
    # EA20/EA dejan de traer 2026; ES es la comparativa España con la
    # misma metodología y los mismos filtros que el área euro.
    assert [(s.id, s.geo) for s in svc.SPECS] == [
        ("paro_area_euro", "EA21"),
        ("paro_espana", "ES"),
        ("pib_area_euro", "EA21"),
        ("pib_espana", "ES"),
    ]
    assert svc.SPECS[0].filters == svc.SPECS[1].filters
    assert svc.SPECS[2].filters == svc.SPECS[3].filters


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
    out = asyncio.run(svc.get_eurostat_indicators(_client(handler_por_geo), TODAY))
    assert out["status"] == "ok" and [i["id"] for i in out["indicators"]] == [
        "paro_area_euro",
        "paro_espana",
        "pib_area_euro",
        "pib_espana",
    ]
    # Procedencia y vintage en cada indicador: dataset, geo y fecha de
    # actualización del dataset, para contrastar sin mezclar series.
    assert [(i["dataset"], i["geo"]) for i in out["indicators"]] == [
        ("une_rt_m", "EA21"),
        ("une_rt_m", "ES"),
        ("namq_10_gdp", "EA21"),
        ("namq_10_gdp", "ES"),
    ]
    assert all(i["actualizado"] for i in out["indicators"])


def test_servicio_un_dataset_caido_es_partial_con_aviso_y_sin_cifra():
    def handler(request: httpx.Request) -> httpx.Response:
        if "namq_10_gdp" in str(request.url):
            return httpx.Response(413, json={})
        return handler_por_geo(request)

    out = asyncio.run(svc.get_eurostat_indicators(_client(handler), TODAY))
    pib_ind = out["indicators"][2]
    assert out["status"] == "partial"
    assert pib_ind["estado"] == "no_disponible" and pib_ind["valor"] is None and pib_ind["aviso"]


def test_servicio_todo_caido_es_unavailable():
    out = asyncio.run(svc.get_eurostat_indicators(_client(lambda r: httpx.Response(500, json={})), TODAY))
    assert out["status"] == "unavailable" and all(i["valor"] is None for i in out["indicators"])


def test_servicio_desfasado_no_es_status_ok():
    out = asyncio.run(svc.get_eurostat_indicators(_client(handler_por_geo), date(2027, 6, 1)))
    assert out["status"] == "partial" and {i["estado"] for i in out["indicators"]} == {"desfasado"}


def test_ruta_eurostat_devuelve_el_resultado_del_servicio(monkeypatch):
    from main import app

    async def fake(*_a, **_k):
        return {"status": "ok", "indicators": []}

    monkeypatch.setattr(svc, "get_eurostat_indicators", fake)
    r = TestClient(app).get("/api/macro-calendar/eurostat")
    assert r.status_code == 200 and r.json() == {"status": "ok", "indicators": []}


def test_parse_valor_ausente_es_none_nunca_cero():
    j = load("une_rt_m_EA21.json")
    last_pos = str(j["dimension"]["time"]["category"]["index"]["2026-10"])
    del j["value"][last_pos]
    s = parse_jsonstat(j, dataset="une_rt_m", geo="EA21")
    assert s.points[-1] == EurostatPoint("2026-10", None)
    assert s.points[-2].value == 6.6 or s.points[-2].value is not None
    ind = svc.build_indicator(svc.SPECS[0], s, TODAY)
    assert ind["periodo"] == "2026-09" and "aún no publica octubre de 2026" in ind["aviso"]


def test_parse_valor_cero_publicado_se_conserva_como_cero():
    j = load("une_rt_m_EA21.json")
    pos = str(j["dimension"]["time"]["category"]["index"]["2026-10"])
    j["value"][pos] = 0
    assert parse_jsonstat(j, dataset="une_rt_m", geo="EA21").points[-1] == EurostatPoint("2026-10", 0.0)


def _captura_peticiones() -> tuple[dict[str, dict[str, str]], httpx.MockTransport]:
    seen: dict[str, dict[str, str]] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        dataset = request.url.path.rsplit("/", 1)[-1]
        seen[f"{dataset}:{request.url.params['geo']}"] = dict(request.url.params)
        return handler_por_geo(request)

    return seen, httpx.MockTransport(handler)


def test_el_servicio_pide_exactamente_las_series_declaradas():
    # Un filtro cambiado (otra unidad, otro ajuste estacional) mostraria OTRA serie sin fallar.
    seen, transport = _captura_peticiones()
    asyncio.run(svc.get_eurostat_indicators(EurostatClient(httpx.AsyncClient(transport=transport)), TODAY))
    assert seen["une_rt_m:EA21"] == {
        "format": "JSON",
        "lang": "EN",
        "geo": "EA21",
        "sinceTimePeriod": "2025-01",
        "s_adj": "SA",
        "age": "TOTAL",
        "unit": "PC_ACT",
        "sex": "T",
    }
    assert seen["namq_10_gdp:EA21"] == {
        "format": "JSON",
        "lang": "EN",
        "geo": "EA21",
        "sinceTimePeriod": "2025-Q1",
        "na_item": "B1GQ",
        "unit": "CLV_PCH_PRE",
        "s_adj": "SCA",
    }
    # La comparativa española pide lo mismo cambiando solo el geo.
    assert seen["une_rt_m:ES"] == {**seen["une_rt_m:EA21"], "geo": "ES"}
    assert seen["namq_10_gdp:ES"] == {**seen["namq_10_gdp:EA21"], "geo": "ES"}


def test_user_agent_neutro_sin_correo():
    assert "@" not in conn._HEADERS["User-Agent"] and "example" not in conn._HEADERS["User-Agent"]


def _cuenta(calls: list[str]):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return handler_por_geo(request)

    return EurostatClient(httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def test_cache_evita_la_segunda_llamada_dentro_del_ttl_y_recarga_al_vencer():
    calls: list[str] = []
    now = [1000.0]
    clock = lambda: now[0]  # noqa: E731
    client = _cuenta(calls)
    asyncio.run(svc.get_eurostat_indicators(client, TODAY, clock))
    assert len(calls) == 4
    now[0] += svc.CACHE_TTL_SECONDS - 1
    asyncio.run(svc.get_eurostat_indicators(client, TODAY, clock))
    assert len(calls) == 4
    now[0] += 2
    asyncio.run(svc.get_eurostat_indicators(client, TODAY, clock))
    assert len(calls) == 8


def test_cache_no_guarda_fallos_y_la_fecha_de_hoy_se_evalua_en_cada_llamada():
    calls: list[str] = []
    bad = EurostatClient(
        httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500, json={})))
    )
    assert asyncio.run(svc.get_eurostat_indicators(bad, TODAY))["status"] == "unavailable"
    client = _cuenta(calls)
    assert asyncio.run(svc.get_eurostat_indicators(client, TODAY))["status"] == "ok"
    assert len(calls) == 4  # el fallo anterior no quedo en cache
    late = asyncio.run(svc.get_eurostat_indicators(client, date(2027, 6, 1)))
    assert len(calls) == 4 and {i["estado"] for i in late["indicators"]} == {"desfasado"}  # cache + hoy nuevo


def test_cache_caduca_a_las_6_horas_en_segundos_literales():
    # Fija el TTL en 21600 s sin leer la constante: un TTL x100 no puede pasar.
    calls: list[str] = []
    now = [1000.0]
    clock = lambda: now[0]  # noqa: E731
    client = _cuenta(calls)
    asyncio.run(svc.get_eurostat_indicators(client, TODAY, clock))
    now[0] += 21599
    asyncio.run(svc.get_eurostat_indicators(client, TODAY, clock))
    assert len(calls) == 4
    now[0] += 2  # 21601 s desde la carga
    asyncio.run(svc.get_eurostat_indicators(client, TODAY, clock))
    assert len(calls) == 8


def test_subset_paro_no_lee_pib_y_compartimos_cache():
    seen = []

    def handler(request):
        seen.append((request.url.path.rsplit("/", 1)[-1], request.url.params["geo"]))
        return handler_por_geo(request)

    client = EurostatClient(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    selected = asyncio.run(svc.get_eurostat_indicators(client, TODAY, unemployment_only=True))
    assert [i["id"] for i in selected["indicators"]] == ["paro_area_euro", "paro_espana"]
    assert sorted(seen) == [("une_rt_m", "EA21"), ("une_rt_m", "ES")]
    assert len(asyncio.run(svc.get_eurostat_indicators(client, TODAY))["indicators"]) == 4
    assert len(seen) == 4 and sum(dataset == "une_rt_m" for dataset, _ in seen) == 2


def test_ruta_eurostat_subset_solo_acepta_paro(monkeypatch):
    from main import app

    seen = []

    async def fake(**kwargs):
        seen.append(kwargs)
        return {"status": "ok", "indicators": []}

    monkeypatch.setattr(svc, "get_eurostat_indicators", fake)
    client = TestClient(app)
    assert client.get("/api/macro-calendar/eurostat", params={"subset": "unemployment"}).status_code == 200
    assert client.get("/api/macro-calendar/eurostat", params={"subset": "gdp"}).status_code == 422
    assert seen == [{"unemployment_only": True}]
