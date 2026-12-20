"""BCE Data Portal: tipos y curva con fixtures REALES del 2026-12-07."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.services import ecb_macro_service as svc
from app.services.connectors import ecb_data as conn
from app.services.connectors.ecb_data import EcbDataClient, EcbDataError, EcbObservation, parse_csv
from app.services.data_source_health import get_data_source_registry

FX = Path(__file__).parent / "fixtures" / "ecb_2026_12_07"
TODAY = date(2026, 12, 8)
DFR, MRO, EURIBOR, YIELD = svc.SPECS


@pytest.fixture(autouse=True)
def _limpia_cache():
    svc.clear_cache()
    yield
    svc.clear_cache()


def text(name: str) -> str:
    return (FX / name).read_text(encoding="utf-8")


def obs(spec: svc.EcbSpec, name: str) -> list[EcbObservation]:
    return parse_csv(text(name), key=f"{spec.flow}.{spec.key}")


def test_parse_real_ultima_observacion_de_cada_serie():
    assert obs(MRO, "mro.csv")[-1] == EcbObservation("FM.B.U2.EUR.4F.KR.MRR_FR.LEV", "2026-09-16", 2.65, "A")
    assert obs(EURIBOR, "euribor3m.csv")[-1].period == "2026-11"
    assert obs(YIELD, "yield10y.csv")[-1].value == pytest.approx(3.2650067122)


def test_parse_ordena_cronologicamente():
    lines = text("yield10y.csv").splitlines()
    shuffled = "\n".join([lines[0], lines[3], lines[1], lines[2]])
    assert [o.period for o in parse_csv(shuffled, key="YC.B.U2.EUR.4F.G_N_A.SV_C_YM.SR_10Y")] == [
        "2026-12-02",
        "2026-12-03",
        "2026-12-04",
    ]


def test_parse_valor_vacio_se_omite_no_se_rellena():
    lines = text("yield10y.csv").splitlines()
    cols = lines[0].split(",")
    row = lines[3].split(",")
    row[cols.index("OBS_VALUE")] = ""
    out = parse_csv("\n".join([lines[0], lines[1], ",".join(row)]), key="YC.B.U2.EUR.4F.G_N_A.SV_C_YM.SR_10Y")
    assert [o.period for o in out] == ["2026-12-02"]


def test_parse_otra_serie_o_columnas_o_valor_ilegible_son_error():
    with pytest.raises(EcbDataError):
        parse_csv(text("mro.csv"), key="FM.OTRA")
    with pytest.raises(EcbDataError):
        parse_csv("a,b\n1,2\n", key="x")
    with pytest.raises(EcbDataError):
        parse_csv("KEY,TIME_PERIOD,OBS_VALUE\nk,2026-01,abc\n", key="k")


def test_indicador_curva_ok_con_fuente_y_periodo():
    ind = svc.build_indicator(YIELD, obs(YIELD, "yield10y.csv"), TODAY)
    assert ind["estado"] == "ok" and ind["aviso"] is None and ind["periodo"] == "2026-12-04"
    assert ind["fuente"] == "BCE" and ind["fuente_url"].startswith("https://data.ecb.europa.eu/")


def test_tipo_mro_es_serie_de_cambios_no_envejece_pero_muestra_desde_cuando():
    ind = svc.build_indicator(MRO, obs(MRO, "mro.csv"), date(2027, 12, 1))
    assert (
        ind["estado"] == "ok"
        and ind["valor"] == 2.65
        and ind["periodo"] == "2026-09-16"
        and ind["tipo"] == "cambio"
    )


@pytest.mark.parametrize(
    ("spec", "limit"), [(YIELD, svc.MAX_AGE_DAYS_DAILY), (EURIBOR, svc.MAX_AGE_DAYS_MONTHLY)]
)
def test_umbral_de_desfase_en_el_borde(spec, limit):
    period = "2026-12-04" if spec is YIELD else "2026-11"
    series = [EcbObservation("k", period, 1.0, None)]
    end = svc._end_of(period)
    assert svc.build_indicator(spec, series, end + timedelta(days=limit))["estado"] == "ok"
    over = svc.build_indicator(spec, series, end + timedelta(days=limit + 1))
    assert over["estado"] == "desfasado" and "desfasado" in over["aviso"] and over["valor"] == 1.0


def test_fecha_futura_o_periodo_ilegible_no_es_ok():
    assert (
        svc.build_indicator(YIELD, [EcbObservation("k", "2026-12-09", 1.0, None)], TODAY)["estado"]
        == "desfasado"
    )
    assert (
        svc.build_indicator(YIELD, [EcbObservation("k", "2026-13-40", 1.0, None)], TODAY)["estado"]
        == "desfasado"
    )
    assert svc.build_indicator(MRO, [EcbObservation("k", "hoy", 1.0, None)], TODAY)["estado"] == "sin_datos"


def test_sin_observaciones_es_sin_datos_y_sin_cifra():
    ind = svc.build_indicator(YIELD, [], TODAY)
    assert (
        ind["estado"] == "sin_datos"
        and ind["valor"] is None
        and "No se muestra ninguna cifra" in ind["aviso"]
    )


def _client(handler) -> EcbDataClient:
    return EcbDataClient(httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def _serve(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if "DFR" in path:
        # CSV sintetico con la forma SDMX real (no hay fixture DFR guardada):
        # serie de cambios, como el MRO.
        return httpx.Response(
            200,
            text="KEY,TIME_PERIOD,OBS_VALUE\nFM.B.U2.EUR.4F.KR.DFR.LEV,2026-09-16,2.4\n",
        )
    name = "mro.csv" if "MRR_FR" in path else "euribor3m.csv" if "EURIBOR" in path else "yield10y.csv"
    return httpx.Response(200, text=text(name))


def test_conector_pasa_flow_clave_y_parametros():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"], seen["q"] = request.url.path, dict(request.url.params)
        return _serve(request)

    asyncio.run(_client(handler).last("YC", YIELD.key, 3))
    assert seen["path"].endswith(f"/YC/{YIELD.key}") and seen["q"] == {
        "lastNObservations": "3",
        "format": "csvdata",
    }


def test_conector_http_error_registra_fallo():
    reg = get_data_source_registry()
    reg.get_status(conn.REGISTRY_KEY).record_success(1.0)
    before = reg.get_status(conn.REGISTRY_KEY).consecutive_failures
    with pytest.raises(EcbDataError):
        asyncio.run(_client(lambda r: httpx.Response(404, text="no")).last("FM", "x"))
    assert reg.get_status(conn.REGISTRY_KEY).consecutive_failures == before + 1
    reg.get_status(conn.REGISTRY_KEY).record_success(1.0)


def test_servicio_todo_ok():
    out = asyncio.run(svc.get_ecb_indicators(_client(_serve), TODAY))
    assert out["status"] == "ok" and [i["id"] for i in out["indicators"]] == [
        "tipo_bce_dfr",
        "tipo_bce_mro",
        "euribor_3m",
        "bono_aaa_10a",
    ]
    dfr = out["indicators"][0]
    assert dfr["valor"] == 2.4 and dfr["periodo"] == "2026-09-16" and dfr["tipo"] == "cambio"


def test_servicio_una_serie_caida_es_partial_sin_cifra():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="x") if "EURIBOR" in request.url.path else _serve(request)

    out = asyncio.run(svc.get_ecb_indicators(_client(handler), TODAY))
    caida = out["indicators"][2]
    assert (
        out["status"] == "partial"
        and caida["estado"] == "no_disponible"
        and caida["valor"] is None
        and caida["aviso"]
    )


def test_servicio_todo_caido_es_unavailable():
    out = asyncio.run(svc.get_ecb_indicators(_client(lambda r: httpx.Response(500, text="x")), TODAY))
    assert out["status"] == "unavailable" and all(i["valor"] is None for i in out["indicators"])


def test_servicio_desfasado_no_es_ok():
    out = asyncio.run(svc.get_ecb_indicators(_client(_serve), date(2027, 6, 1)))
    assert out["status"] == "partial"
    assert [i["estado"] for i in out["indicators"]] == ["ok", "ok", "desfasado", "desfasado"]


def test_ruta_ecb_devuelve_el_servicio(monkeypatch):
    from main import app

    async def fake(*_a, **_k):
        return {"status": "ok", "indicators": []}

    monkeypatch.setattr(svc, "get_ecb_indicators", fake)
    r = TestClient(app).get("/api/macro-calendar/ecb")
    assert r.status_code == 200 and r.json() == {"status": "ok", "indicators": []}


def test_el_servicio_pide_exactamente_las_series_declaradas():
    # Una clave cambiada mostraria OTRA serie del BCE sin fallar.
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return _serve(request)

    asyncio.run(svc.get_ecb_indicators(_client(handler), TODAY))
    assert sorted(p.split("/service/data/")[-1] for p in paths) == sorted(
        [
            "FM/B.U2.EUR.4F.KR.DFR.LEV",
            "FM/B.U2.EUR.4F.KR.MRR_FR.LEV",
            "FM/M.U2.EUR.RT.MM.EURIBOR3MD_.HSTA",
            "YC/B.U2.EUR.4F.G_N_A.SV_C_YM.SR_10Y",
        ]
    )


def test_user_agent_neutro_sin_correo():
    assert "@" not in conn._HEADERS["User-Agent"] and "example" not in conn._HEADERS["User-Agent"]


def test_cache_dentro_del_ttl_no_repite_llamadas_y_recarga_al_vencer():
    calls: list[str] = []
    now = [1000.0]

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return _serve(request)

    client = _client(handler)
    clock = lambda: now[0]  # noqa: E731
    asyncio.run(svc.get_ecb_indicators(client, TODAY, clock))
    assert len(calls) == 4
    now[0] += svc.CACHE_TTL_SECONDS - 1
    asyncio.run(svc.get_ecb_indicators(client, TODAY, clock))
    assert len(calls) == 4
    now[0] += 2
    asyncio.run(svc.get_ecb_indicators(client, TODAY, clock))
    assert len(calls) == 8


def test_cache_no_guarda_fallos_y_hoy_se_evalua_cada_vez():
    calls: list[str] = []

    def ok(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return _serve(request)

    assert (
        asyncio.run(svc.get_ecb_indicators(_client(lambda r: httpx.Response(500, text="x")), TODAY))["status"]
        == "unavailable"
    )
    client = _client(ok)
    assert asyncio.run(svc.get_ecb_indicators(client, TODAY))["status"] == "ok" and len(calls) == 4
    late = asyncio.run(svc.get_ecb_indicators(client, date(2027, 6, 1)))
    assert len(calls) == 4 and [i["estado"] for i in late["indicators"]] == [
        "ok",
        "ok",
        "desfasado",
        "desfasado",
    ]


def test_cache_caduca_a_las_6_horas_en_segundos_literales():
    calls: list[str] = []
    now = [1000.0]

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return _serve(request)

    client = _client(handler)
    clock = lambda: now[0]  # noqa: E731
    asyncio.run(svc.get_ecb_indicators(client, TODAY, clock))
    now[0] += 21599
    asyncio.run(svc.get_ecb_indicators(client, TODAY, clock))
    assert len(calls) == 4
    now[0] += 2
    asyncio.run(svc.get_ecb_indicators(client, TODAY, clock))
    assert len(calls) == 8


def test_umbral_diario_son_7_dias_y_el_mensual_62_en_dias_literales():
    # Sin leer las constantes: 99 d o 600 d no pueden pasar.
    d = [EcbObservation("k", "2026-12-04", 1.0, None)]
    assert svc.build_indicator(YIELD, d, date(2026, 12, 11))["estado"] == "ok"
    assert svc.build_indicator(YIELD, d, date(2026, 12, 12))["estado"] == "desfasado"
    m = [EcbObservation("k", "2026-11", 1.0, None)]
    assert svc.build_indicator(EURIBOR, m, date(2027, 1, 31))["estado"] == "ok"
    assert svc.build_indicator(EURIBOR, m, date(2027, 2, 1))["estado"] == "desfasado"


def test_subset_mro_no_lee_euribor_ni_curva_y_compartimos_cache():
    paths = []

    def handler(request):
        paths.append(request.url.path)
        return _serve(request)

    client = _client(handler)
    selected = asyncio.run(svc.get_ecb_indicators(client, TODAY, mro_only=True))
    assert [i["id"] for i in selected["indicators"]] == ["tipo_bce_mro"]
    assert len(paths) == 1 and paths[0].endswith(MRO.key)
    assert len(asyncio.run(svc.get_ecb_indicators(client, TODAY))["indicators"]) == 4
    assert len(paths) == 4 and sum(p.endswith(MRO.key) for p in paths) == 1


def test_ruta_bce_subset_solo_acepta_mro(monkeypatch):
    from main import app

    seen = []

    async def fake(**kwargs):
        seen.append(kwargs)
        return {"status": "ok", "indicators": []}

    monkeypatch.setattr(svc, "get_ecb_indicators", fake)
    client = TestClient(app)
    assert client.get("/api/macro-calendar/ecb", params={"subset": "mro"}).status_code == 200
    assert client.get("/api/macro-calendar/ecb", params={"subset": "euribor"}).status_code == 422
    assert seen == [{"mro_only": True}]


@pytest.mark.parametrize("spec", [DFR, MRO])
def test_tipo_oficial_solo_muestra_cambio_vigente(spec):
    announced = [EcbObservation("k", "2026-09-16", 2.4, None), EcbObservation("k", "2026-12-23", 2.75, None)]
    before = svc.build_indicator(spec, announced, date(2026, 12, 20))
    assert (before["estado"], before["periodo"], before["valor"]) == ("ok", "2026-09-16", 2.4)
    effective = svc.build_indicator(spec, announced, date(2026, 12, 23))
    assert (effective["estado"], effective["periodo"], effective["valor"]) == ("ok", "2026-12-23", 2.75)


def test_tipo_solo_futuro_no_publica_cifra_ni_periodo_vigente():
    future = [EcbObservation("k", "2026-12-23", 2.75, None)]
    result = svc.build_indicator(MRO, future, TODAY)
    assert (result["estado"], result["valor"], result["periodo"]) == ("sin_datos", None, None)


@pytest.mark.parametrize("subset", [None, "mro"])
def test_ruta_bce_cambia_tipo_en_fecha_efectiva_sin_volver_a_pedir_csv(monkeypatch, subset):
    from main import app

    calls = []
    day = [date(2026, 12, 20)]

    def handler(request):
        calls.append(request.url.path)
        if not request.url.path.endswith(MRO.key):
            return _serve(request)
        key = f"FM.{MRO.key}"
        return httpx.Response(
            200, text=f"KEY,TIME_PERIOD,OBS_VALUE\n{key},2026-09-16,2.65\n{key},2026-12-23,2.90\n"
        )

    upstream = _client(handler)
    monkeypatch.setattr(svc, "EcbDataClient", lambda: upstream)
    monkeypatch.setattr(svc, "local_today", lambda: day[0])
    client = TestClient(app)

    def effective():
        response = client.get("/api/macro-calendar/ecb", params={"subset": subset} if subset else {})
        assert response.status_code == 200
        return next(item for item in response.json()["indicators"] if item["id"] == "tipo_bce_mro")

    assert effective()["valor"] == 2.65
    day[0] = date(2026, 12, 23)
    assert effective()["valor"] == 2.90
    assert len(calls) == (1 if subset else 4)
