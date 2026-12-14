"""P11: BoE (IUDBEDR) y Bundesbank (BBSIS), formas medidas el 2026-12-14
contra las APIs publicas sin clave (BoE: ultimo 2026-12-11, 4 %; Bund 10a:
ultimo 2026-12-11, 3,18 %). Licencias: OGL v3.0 / reuso ESCB citando fuente.
"""

from __future__ import annotations

import asyncio
from datetime import date

import httpx
import pytest

from app.services import boe_macro_service as boe_svc
from app.services import bundesbank_macro_service as bbk_svc
from app.services.connectors.boe_iadb import BoeClient, BoeError
from app.services.connectors.boe_iadb import parse_csv as boe_parse
from app.services.connectors.bundesbank_sdmx import (
    BundesbankClient,
    BundesbankError,
)
from app.services.connectors.bundesbank_sdmx import parse_csv as bbk_parse
from app.services.macro_source_registry import sources_for_question

TODAY = date(2026, 12, 14)
BOE_CSV = "DATE,IUDBEDR\n10 Dec 2026,4\n11 Dec 2026,4\n"
BBK_HEADER = "DATAFLOW;TIME_PERIOD;OBS_VALUE;BBK_ID;BBK_UNIT"
BBK_ID = "BBSIS.D.I.ZAR.ZI.EUR.S1311.B.A604.R10XX.R.A.A._Z._Z.A"
BBK_CSV = (
    "\ufeff" + BBK_HEADER + "\n"
    f"BBK:BBSIS(1.0);2026-12-10;3.21;{BBK_ID};PROZENT\n"
    f"BBK:BBSIS(1.0);2026-12-11;3.18;{BBK_ID};PROZENT\n"
)


@pytest.fixture(autouse=True)
def _clear():
    boe_svc.clear_cache()
    bbk_svc.clear_cache()
    yield
    boe_svc.clear_cache()
    bbk_svc.clear_cache()


def test_boe_parse_measured_shape():
    obs = boe_parse(BOE_CSV)
    assert [(o.period, o.value) for o in obs] == [("2026-12-10", 4.0), ("2026-12-11", 4.0)]


def test_boe_parse_rejects_wrong_series_bad_value_and_bad_date():
    with pytest.raises(BoeError):
        boe_parse("DATE,IUDSOIA\n11 Dec 2026,3.9\n")
    with pytest.raises(BoeError):
        boe_parse("DATE,IUDBEDR\n11 Dec 2026,n/d\n")
    with pytest.raises(BoeError):
        boe_parse("DATE,IUDBEDR\n2026-12-11,4\n")


def test_boe_empty_value_skipped_never_zero():
    obs = boe_parse("DATE,IUDBEDR\n10 Dec 2026,\n11 Dec 2026,4\n")
    assert [o.period for o in obs] == ["2026-12-11"]


def test_bbk_parse_measured_shape():
    obs = bbk_parse(BBK_CSV)
    assert [(o.period, o.value) for o in obs] == [("2026-12-10", 3.21), ("2026-12-11", 3.18)]


def test_bbk_parse_rejects_other_series_unit_and_bad_value():
    with pytest.raises(BundesbankError):
        bbk_parse(BBK_CSV.replace(BBK_ID, "BBDP1.M.DE.N.VPI.C.A00000.I20.A"))
    with pytest.raises(BundesbankError):
        bbk_parse(BBK_CSV.replace("PROZENT", "2020=100"))
    with pytest.raises(BundesbankError):
        bbk_parse(BBK_CSV.replace("3.18", "n/d"))


def test_indicators_ok_stale_future_and_empty():
    ok = boe_svc.build_indicator(boe_parse(BOE_CSV), TODAY)
    assert ok["estado"] == "ok" and ok["valor"] == 4.0 and ok["periodo"] == "2026-12-11"
    stale = bbk_svc.build_indicator(bbk_parse(BBK_CSV), date(2027, 2, 1))
    assert stale["estado"] == "desfasado" and stale["valor"] == 3.18 and stale["aviso"]
    future = boe_svc.build_indicator(boe_parse("DATE,IUDBEDR\n11 Dec 2027,4\n"), TODAY)
    assert future["estado"] == "sin_datos" and future["valor"] is None
    empty = bbk_svc.build_indicator([], TODAY)
    assert empty["estado"] == "sin_datos" and empty["valor"] is None


def test_services_live_shape_and_attribution():
    def boe_handler(request):
        assert request.url.params["SeriesCodes"] == "IUDBEDR"
        return httpx.Response(200, text=BOE_CSV)

    def bbk_handler(request):
        assert request.url.params["format"] == "sdmx_csv"
        return httpx.Response(200, text=BBK_CSV)

    boe = asyncio.run(
        boe_svc.get_boe_indicators(
            BoeClient(httpx.AsyncClient(transport=httpx.MockTransport(boe_handler))), today=TODAY
        )
    )
    assert boe["status"] == "ok" and "Open Government Licence" in boe["atribucion"]
    assert boe["indicators"][0]["valor"] == 4.0

    bbk = asyncio.run(
        bbk_svc.get_bundesbank_indicators(
            BundesbankClient(httpx.AsyncClient(transport=httpx.MockTransport(bbk_handler))), today=TODAY
        )
    )
    assert bbk["status"] == "ok" and bbk["atribucion"] == "Source: Deutsche Bundesbank"
    assert bbk["indicators"][0]["valor"] == 3.18


def test_services_down_never_invent_a_figure():
    def handler(request):
        return httpx.Response(503, text="down")

    boe = asyncio.run(
        boe_svc.get_boe_indicators(
            BoeClient(httpx.AsyncClient(transport=httpx.MockTransport(handler))), today=TODAY
        )
    )
    assert boe["status"] == "unavailable"
    assert boe["indicators"][0]["valor"] is None
    assert boe["indicators"][0]["estado"] == "no_disponible"


def test_routing_direct_questions_only_never_panorama():
    assert [s.id for s in sources_for_question("¿A cuánto está el Bank Rate del Banco de Inglaterra?")] == ["boe"]
    assert [s.id for s in sources_for_question("¿Cómo va el Bund a 10 años según el Bundesbank?")] == ["bundesbank"]
    panorama = [s.id for s in sources_for_question("Dame el contexto macro")]
    assert "boe" not in panorama and "bundesbank" not in panorama
