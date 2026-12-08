"""BLS Public API v1: fixture REAL capturado el 2026-12-08 (3 series, 2025-2026)."""

from __future__ import annotations

import asyncio
import json
from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.services import bls_macro_service as svc
from app.services.connectors import bls as conn
from app.services.connectors.bls import BlsClient, BlsError, BlsPoint, parse_series
from app.services.data_source_health import get_data_source_registry

FX = Path(__file__).parent / "fixtures" / "bls_2026_12_08" / "three_series.json"
REAL = json.loads(FX.read_text(encoding="utf-8"))
TODAY = date(2026, 12, 8)
PARO, EMPLEO, CPI = svc.SPECS


@pytest.fixture(autouse=True)
def _limpia_cache():
    svc.clear_cache()
    yield
    svc.clear_cache()


def _client(handler) -> BlsClient:
    return BlsClient(client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def _ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=REAL)


def test_parse_real_ultimo_mes_y_valor():
    s = parse_series(REAL)
    assert s["LNS14000000"][-1] == BlsPoint("2026-11", 4.0, False)
    assert s["CUUR0000SA0"][-1] == BlsPoint("2026-10", 337.511, False)
    assert s["CES0000000001"][-1] == BlsPoint("2026-11", 159209.0, True)  # nota P = preliminar
    assert [p.period for p in s["LNS14000000"]] == sorted(p.period for p in s["LNS14000000"])


def test_parse_descarta_media_anual_m13():
    payload = {
        "status": "REQUEST_SUCCEEDED",
        "Results": {
            "series": [
                {
                    "seriesID": "X",
                    "data": [
                        {"year": "2025", "period": "M13", "value": "9.9", "footnotes": [{}]},
                        {"year": "2025", "period": "M12", "value": "4.1", "footnotes": [{}]},
                    ],
                }
            ]
        },
    }
    assert parse_series(payload)["X"] == [BlsPoint("2025-12", 4.1, False)]


def test_parse_valor_guion_es_none_nunca_cero():
    payload = {
        "status": "REQUEST_SUCCEEDED",
        "Results": {
            "series": [
                {
                    "seriesID": "X",
                    "data": [
                        {
                            "year": "2025",
                            "period": "M10",
                            "value": "-",
                            "footnotes": [{"code": "1", "text": "no data"}],
                        },
                    ],
                }
            ]
        },
    }
    assert parse_series(payload)["X"] == [BlsPoint("2025-10", None, False)]


def test_valor_cero_publicado_se_conserva():
    payload = {
        "status": "REQUEST_SUCCEEDED",
        "Results": {
            "series": [
                {
                    "seriesID": "X",
                    "data": [{"year": "2025", "period": "M01", "value": "0.0", "footnotes": [{}]}],
                }
            ]
        },
    }
    assert parse_series(payload)["X"][0].value == 0.0


@pytest.mark.parametrize(
    "payload",
    [
        {"status": "REQUEST_NOT_PROCESSED", "message": ["daily threshold reached"], "Results": {}},
        {"status": "REQUEST_SUCCEEDED"},
        [],
        None,
    ],
)
def test_cuota_agotada_o_formato_inesperado_es_error(payload):
    with pytest.raises(BlsError):
        parse_series(payload)


def test_el_conector_pide_exactamente_las_series_y_anos():
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert (
            request.method == "POST"
            and str(request.url) == "https://api.bls.gov/publicAPI/v1/timeseries/data/"
        )
        seen.append(json.loads(request.content))
        return _ok(request)

    asyncio.run(svc.get_bls_indicators(_client(handler), TODAY))
    assert seen == [
        {"seriesid": ["LNS14000000", "CES0000000001", "CUUR0000SA0"], "startyear": "2025", "endyear": "2026"}
    ]


def test_user_agent_neutro_sin_correo():
    ua = conn._HEADERS["User-Agent"]
    assert ua == "GerarAI-macro/1.0" and "@" not in ua


def test_indicadores_reales_con_fuente_mes_y_preliminar():
    r = asyncio.run(svc.get_bls_indicators(_client(_ok), TODAY))
    by = {i["id"]: i for i in r["indicators"]}
    assert r["status"] == "ok"
    assert (by["bls_paro"]["valor"], by["bls_paro"]["periodo"], by["bls_paro"]["periodo_texto"]) == (
        4.0,
        "2026-11",
        "noviembre de 2026",
    )
    assert by["bls_cpi"]["valor"] == 337.511 and by["bls_cpi"]["periodo"] == "2026-10"
    assert by["bls_empleo"]["aviso"] == "Dato preliminar según el BLS."
    assert by["bls_paro"]["fuente"].startswith("U.S. Bureau of Labor Statistics")
    assert by["bls_paro"]["fuente_url"] == "https://data.bls.gov/timeseries/LNS14000000"


def test_atribucion_cita_fecha_de_consulta_y_descargo():
    r = asyncio.run(svc.get_bls_indicators(_client(_ok), TODAY))
    assert r["atribucion"] == (
        "Fuente: U.S. Bureau of Labor Statistics (BLS), API pública, datos consultados el 8 de diciembre de 2026. "
        "BLS.gov no puede garantizar los datos ni los análisis derivados de ellos una vez recuperados de BLS.gov."
    )


def test_la_fecha_de_consulta_es_la_de_la_carga_no_la_de_hoy_al_servir_de_cache():
    now = [1000.0]
    clock = lambda: now[0]  # noqa: E731
    client = _client(_ok)
    asyncio.run(svc.get_bls_indicators(client, TODAY, clock))
    now[0] += 3600
    r = asyncio.run(svc.get_bls_indicators(client, date(2026, 12, 9), clock))
    assert "consultados el 8 de diciembre de 2026" in r["atribucion"]


def test_mes_sin_valor_avisa_y_muestra_el_anterior_con_su_mes():
    pts = [BlsPoint("2026-09", 4.4, False), BlsPoint("2026-10", None, False)]
    ind = svc.build_indicator(PARO, pts, TODAY)
    assert ind["valor"] == 4.4 and ind["periodo"] == "2026-09" and ind["estado"] == "ok"
    assert "aún no publica octubre de 2026" in ind["aviso"] and "septiembre de 2026" in ind["aviso"]


def test_serie_sin_ningun_valor_es_sin_datos():
    ind = svc.build_indicator(PARO, [BlsPoint("2026-10", None, False)], TODAY)
    assert ind["estado"] == "sin_datos" and ind["valor"] is None and "ninguna cifra" in ind["aviso"]


def test_umbral_de_desfase_75_dias_literales():
    pts = [BlsPoint("2026-09", 4.4, False)]  # fin de mes: 30 sep
    assert svc.build_indicator(PARO, pts, date(2026, 12, 14))["estado"] == "ok"  # 75 d
    old = svc.build_indicator(PARO, pts, date(2026, 12, 15))  # 76 d
    assert old["estado"] == "desfasado" and "Dato desfasado" in old["aviso"] and old["valor"] == 4.4


def test_cache_caduca_a_las_12_horas_en_segundos_literales():
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return _ok(request)

    now = [1000.0]
    clock = lambda: now[0]  # noqa: E731
    client = _client(handler)
    asyncio.run(svc.get_bls_indicators(client, TODAY, clock))
    now[0] += 43199
    asyncio.run(svc.get_bls_indicators(client, TODAY, clock))
    assert len(calls) == 1
    now[0] += 2
    asyncio.run(svc.get_bls_indicators(client, TODAY, clock))
    assert len(calls) == 2


def test_cuota_agotada_no_se_cachea_y_no_muestra_cifra():
    calls: list[int] = []

    def agotada(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(
            200, json={"status": "REQUEST_NOT_PROCESSED", "message": ["limit"], "Results": {}}
        )

    client = _client(agotada)
    r = asyncio.run(svc.get_bls_indicators(client, TODAY))
    assert r["status"] == "unavailable" and r["atribucion"] == ""
    assert all(i["valor"] is None and i["estado"] == "no_disponible" for i in r["indicators"])
    asyncio.run(svc.get_bls_indicators(client, TODAY))
    assert len(calls) == 2


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500, text="x"),
        httpx.Response(200, text="<html>"),
        httpx.Response(404, text="x"),
    ],
)
def test_http_y_no_json_son_no_disponible(response):
    r = asyncio.run(svc.get_bls_indicators(_client(lambda req: response), TODAY))
    assert r["status"] == "unavailable"


def test_conector_registra_fallo_y_exito_en_el_registro_de_salud():
    st = get_data_source_registry().get_status(conn.REGISTRY_KEY)
    st.record_success(1.0)
    asyncio.run(svc.get_bls_indicators(_client(lambda req: httpx.Response(404, text="x")), TODAY))
    assert st.consecutive_failures == 1
    svc.clear_cache()
    asyncio.run(svc.get_bls_indicators(_client(_ok), TODAY))
    assert st.consecutive_failures == 0


def test_cuota_agotada_cuenta_como_fallo_de_la_fuente():
    st = get_data_source_registry().get_status(conn.REGISTRY_KEY)
    st.record_success(1.0)
    bad = {"status": "REQUEST_NOT_PROCESSED", "message": ["limit"], "Results": {}}
    asyncio.run(svc.get_bls_indicators(_client(lambda req: httpx.Response(200, json=bad)), TODAY))
    assert st.consecutive_failures == 1


def test_serie_ausente_en_la_respuesta_es_sin_datos_no_inventada():
    ind = svc.build_indicator(CPI, [], TODAY)
    assert ind["estado"] == "sin_datos" and ind["valor"] is None


def test_ruta_bls_devuelve_el_resultado_del_servicio(monkeypatch):
    from main import app

    async def fake():
        return {"status": "ok", "atribucion": "a", "indicators": []}

    monkeypatch.setattr(svc, "get_bls_indicators", fake)
    r = TestClient(app).get("/api/macro-calendar/bls")
    assert r.status_code == 200 and r.json()["atribucion"] == "a"


def test_source_row_periodo_mas_reciente():
    r = asyncio.run(svc.get_bls_indicators(_client(_ok), TODAY))
    row = svc.source_row(r)
    assert row["id"] == "bls" and row["periodo"] == "2026-11" and row["estado"] == "ok"


@pytest.mark.parametrize("raw", ["nan", "NaN", "inf", "-inf", "Infinity"])
def test_nan_e_infinito_son_dato_ausente_nunca_cifra(raw):
    payload = {
        "status": "REQUEST_SUCCEEDED",
        "Results": {
            "series": [
                {
                    "seriesID": "X",
                    "data": [{"year": "2025", "period": "M10", "value": raw, "footnotes": [{}]}],
                }
            ]
        },
    }
    assert parse_series(payload)["X"] == [BlsPoint("2025-10", None, False)]


def test_cache_expira_exactamente_a_las_12_horas():
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return _ok(request)

    now = [1000.0]
    clock = lambda: now[0]  # noqa: E731
    client = _client(handler)
    asyncio.run(svc.get_bls_indicators(client, TODAY, clock))
    now[0] += 43200  # justo el limite: ya no vale
    asyncio.run(svc.get_bls_indicators(client, TODAY, clock))
    assert len(calls) == 2


def test_un_solo_indicador_mostrable_es_partial_con_los_otros_sin_cifra():
    partial = json.loads(json.dumps(REAL))
    for s in partial["Results"]["series"]:
        if s["seriesID"] != "LNS14000000":
            s["data"] = []
    r = asyncio.run(svc.get_bls_indicators(_client(lambda req: httpx.Response(200, json=partial)), TODAY))
    by = {i["id"]: i for i in r["indicators"]}
    assert r["status"] == "partial"
    assert by["bls_paro"]["estado"] == "ok" and by["bls_paro"]["valor"] == 4.0
    assert by["bls_cpi"]["estado"] == "sin_datos" and by["bls_cpi"]["valor"] is None
    assert by["bls_empleo"]["estado"] == "sin_datos" and by["bls_empleo"]["valor"] is None


def test_429_agotado_en_el_servicio_es_unavailable_sin_cifra_y_no_se_cachea():
    from app.services.connectors.base import UpstreamRateLimited

    class Limited:
        calls = 0

        async def series(self, *a, **k):
            Limited.calls += 1
            raise UpstreamRateLimited("429")

    r = asyncio.run(svc.get_bls_indicators(Limited(), TODAY))
    assert r["status"] == "unavailable" and r["atribucion"] == ""
    assert all(i["valor"] is None and i["estado"] == "no_disponible" for i in r["indicators"])
    asyncio.run(svc.get_bls_indicators(Limited(), TODAY))
    assert Limited.calls == 2
