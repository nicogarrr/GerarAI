"""DBnomics/FMI WEO: forma documentada de la API v22 (docs.db.nomics.world,
leida 2026-12-14). La serie WEO trae estimacion del ano en curso y
proyecciones: solo se muestra el ultimo ano cerrado."""

from __future__ import annotations

import asyncio
from datetime import date

import httpx
import pytest

from app.services import dbnomics_macro_service as svc
from app.services.connectors.dbnomics import DbnomicsClient, DbnomicsError, parse_series

TODAY = date(2026, 12, 14)


def _payload(series_code="ESP.GGXWDG_NGDP.pcent_gdp", periods=None, values=None, **doc_patch):
    doc = {
        "provider_code": "IMF",
        "dataset_code": "WEO:2026-10",
        "series_code": series_code,
        "period": periods if periods is not None else ["2024", "2025", "2026", "2027"],
        "value": values if values is not None else [101.4, 100.5, 97.6, 95.2],
        "indexed_at": "2026-10-20T00:00:00Z",
    }
    doc.update(doc_patch)
    return {"series": {"docs": [doc]}}


def _parse(payload):
    return parse_series(payload, provider="IMF", dataset_prefix="WEO", series_code="ESP.GGXWDG_NGDP")


def test_parse_series_accepts_unit_suffix_and_na_is_absent_not_zero():
    series = _parse(_payload(values=[101.4, "NA", 97.6, None]))
    assert [(o.period, o.value) for o in series.observations] == [("2024", 101.4), ("2026", 97.6)]
    assert series.dataset_code == "WEO:2026-10"


def test_parse_series_rejects_other_provider_dataset_series_and_shape():
    with pytest.raises(DbnomicsError):
        _parse(_payload(provider_code="Eurostat"))
    with pytest.raises(DbnomicsError):
        _parse(_payload(dataset_code="IFS:2026-10"))
    with pytest.raises(DbnomicsError):
        _parse(_payload(series_code="DEU.GGXWDG_NGDP.pcent_gdp"))
    with pytest.raises(DbnomicsError):
        _parse(_payload(periods=["2025"], values=[1.0, 2.0]))
    with pytest.raises(DbnomicsError):
        _parse({"series": {"docs": []}})
    with pytest.raises(DbnomicsError):
        _parse(_payload(values=[101.4, "basura", 97.6, 95.2]))


def test_indicator_shows_last_closed_year_never_projection():
    spec = svc.SPECS[0]
    item = svc.build_indicator(spec, _parse(_payload()), TODAY)
    # 2026 es estimacion y 2027 proyeccion WEO: manda 2025, ano cerrado.
    assert item["estado"] == "ok" and item["periodo"] == "2025" and item["valor"] == 100.5
    assert item["fuente"] == "FMI (WEO) vía DBnomics" and item["geo"] == "ESP"


def test_indicator_stale_and_no_closed_year():
    spec = svc.SPECS[0]
    stale = svc.build_indicator(
        spec, _parse(_payload(periods=["2022", "2026"], values=[113.2, 97.6])), TODAY
    )
    assert stale["estado"] == "desfasado" and stale["periodo"] == "2022" and stale["aviso"]
    none_closed = svc.build_indicator(
        spec, _parse(_payload(periods=["2026", "2027"], values=[97.6, 95.2])), TODAY
    )
    assert none_closed["estado"] == "sin_datos" and none_closed["valor"] is None


def test_get_indicators_both_countries_with_imf_attribution():
    svc.clear_cache()

    async def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        assert "/series/IMF/WEO:latest/" in url
        code = url.rsplit("/", 1)[1].split("?")[0]
        value = 100.5 if code.startswith("ESP") else 64.0
        return httpx.Response(
            200,
            json=_payload(
                series_code=f"{code}.pcent_gdp",
                periods=["2025", "2026"],
                values=[value, value - 1],
            ),
        )

    client = DbnomicsClient(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    result = asyncio.run(svc.get_dbnomics_indicators(client=client, today=TODAY))
    assert result["status"] == "ok"
    assert [i["valor"] for i in result["indicators"]] == [100.5, 64.0]
    assert result["atribucion"].startswith("Source: International Monetary Fund")


def test_get_indicators_upstream_failure_is_unavailable_not_zero():
    svc.clear_cache()

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="down")

    client = DbnomicsClient(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    result = asyncio.run(svc.get_dbnomics_indicators(client=client, today=TODAY))
    assert result["status"] == "unavailable"
    assert all(i["valor"] is None and i["estado"] == "no_disponible" for i in result["indicators"])
