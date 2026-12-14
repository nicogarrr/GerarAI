"""BIS WS_CBPOL: CSV con la forma medida el 2026-12-14 contra la API publica
(D.US, lastNObservations=5, format=csv; ultimo periodo 2026-12-08)."""

from __future__ import annotations

import asyncio
from datetime import date

import httpx
import pytest

from app.services import bis_macro_service as svc
from app.services.connectors.bis_sdmx import BisClient, BisError, parse_csv

TODAY = date(2026, 12, 14)
HEADER = (
    "FREQ,REF_AREA,UNIT_MEASURE,UNIT_MULT,TIME_FORMAT,COMPILATION,DECIMALS,"
    "SOURCE_REF,SUPP_INFO_BREAKS,TITLE,TIME_PERIOD,OBS_VALUE,OBS_STATUS,OBS_CONF,OBS_PRE_BREAK"
)


def _csv(area: str, rows: list[tuple[str, str]]) -> str:
    lines = [HEADER]
    for period, value in rows:
        lines.append(
            f"D,{area},368,0,,compilation,4,source,,Central bank policy rates,{period},{value},A,F,"
        )
    return "\n".join(lines) + "\n"


US_CSV = _csv("US", [("2026-12-07", "3.875"), ("2026-12-08", "3.875")])


def _client(handler) -> BisClient:
    return BisClient(httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def test_parse_csv_measured_shape_and_sorting():
    obs = parse_csv(_csv("US", [("2026-12-08", "3.875"), ("2026-12-07", "3.875")]), ref_area="US")
    assert [(o.period, o.value) for o in obs] == [("2026-12-07", 3.875), ("2026-12-08", 3.875)]


def test_parse_csv_rejects_other_area_missing_columns_and_bad_value():
    with pytest.raises(BisError):
        parse_csv(_csv("GB", [("2026-12-08", "4.0")]), ref_area="US")
    with pytest.raises(BisError):
        parse_csv("FREQ,REF_AREA\nD,US\n", ref_area="US")
    with pytest.raises(BisError):
        parse_csv(_csv("US", [("2026-12-08", "n/d")]), ref_area="US")


def test_parse_csv_skips_empty_value_never_zero():
    obs = parse_csv(_csv("US", [("2026-12-07", ""), ("2026-12-08", "3.875")]), ref_area="US")
    assert [o.period for o in obs] == ["2026-12-08"]


def test_indicator_ok_stale_future_and_empty():
    spec = svc.SPECS[0]
    ok = svc.build_indicator(spec, parse_csv(US_CSV, ref_area="US"), TODAY)
    assert ok["estado"] == "ok" and ok["valor"] == 3.875 and ok["periodo"] == "2026-12-08"
    assert ok["fuente"] == "BIS" and ok["dataset"] == "WS_CBPOL" and ok["geo"] == "US"
    stale = svc.build_indicator(spec, parse_csv(_csv("US", [("2026-11-01", "4.0")]), ref_area="US"), TODAY)
    assert stale["estado"] == "desfasado" and stale["aviso"]
    future_only = svc.build_indicator(
        spec, parse_csv(_csv("US", [("2027-01-01", "9.9")]), ref_area="US"), TODAY
    )
    assert future_only["estado"] == "sin_datos" and future_only["valor"] is None
    empty = svc.build_indicator(spec, [], TODAY)
    assert empty["estado"] == "sin_datos" and empty["valor"] is None


def test_euro_area_name_declares_deposit_facility_not_mro():
    xm = next(s for s in svc.SPECS if s.ref_area == "XM")
    assert "facilidad de deposito" in xm.nombre and "no el MRO" in xm.nombre


def test_get_indicators_all_areas_and_attribution():
    svc.clear_cache()
    values = {"US": "3.875", "GB": "4.0", "XM": "2.0"}

    async def handler(request: httpx.Request) -> httpx.Response:
        area = str(request.url).rsplit("D.", 1)[1].split("?")[0]
        assert "WS_CBPOL/1.0" in str(request.url)
        return httpx.Response(200, text=_csv(area, [("2026-12-08", values[area])]))

    result = asyncio.run(svc.get_bis_indicators(client=_client(handler), today=TODAY))
    assert result["status"] == "ok"
    assert result["atribucion"] == "Source: Bank for International Settlements (BIS)"
    assert [i["valor"] for i in result["indicators"]] == [3.875, 4.0, 2.0]
    assert all(i["consultado_en"] for i in result["indicators"])


def test_get_indicators_upstream_failure_is_unavailable_not_zero():
    svc.clear_cache()

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="down")

    result = asyncio.run(svc.get_bis_indicators(client=_client(handler), today=TODAY))
    assert result["status"] == "unavailable"
    assert all(i["valor"] is None and i["estado"] == "no_disponible" for i in result["indicators"])
