"""Liquidez neta de la Fed: fragmentos REALES del H.4.1 del 2026-12-03 (capturado el 2026-12-10)."""

from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path

import httpx
import pytest

from app.services import fed_liquidity_service as svc
from app.services.connectors import fed_h41 as conn
from app.services.connectors.fed_h41 import FedH41Client, H41Error

FX = Path(__file__).parent / "fixtures" / "fed_h41_2026_12_10" / "h41_fragmentos.txt"
TEXT = FX.read_text(encoding="utf-8")
TODAY = date(2026, 12, 10)


@pytest.fixture(autouse=True)
def _limpia_cache():
    svc.clear_cache()
    yield
    svc.clear_cache()


def _client(status: int = 200, body: str | None = None):
    html = body if body is not None else f"<html><script>var x=1;</script><body><p>{TEXT}</p></body></html>"

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, text=html)

    return FedH41Client(client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def test_parse_cifras_reales_del_3_dic_2026():
    snap = conn.parse_h41(TEXT)
    assert snap.release_date == date(2026, 12, 3)
    assert snap.wednesday == date(2026, 12, 2)
    assert snap.total_assets == 6_737_773
    assert snap.tga == 944_665
    assert snap.rrp_others == 876
    assert snap.rrp_foreign_official == 333_263
    assert svc.net_liquidity(snap) == 6_737_773 - 944_665 - 876 == 5_792_232


def test_html_to_text_quita_etiquetas_scripts_y_nbsp():
    text = conn.html_to_text("<div>a&#xa0;b<script>no()</script><td>1,5</td></div>")
    assert text == "a b 1,5"


def test_tga_que_no_casa_entre_tablas_se_rechaza():
    bad = TEXT.replace("U.S. Treasury, General Account 944,665 + 21,102", "U.S. Treasury, General Account 944,000 + 21,102")
    with pytest.raises(H41Error, match="TGA"):
        conn.parse_h41(bad)


def test_reverse_repos_que_no_suman_se_rechazan():
    bad = TEXT.replace("Others 434 + 68 - 4,748 876", "Others 434 + 68 - 4,748 999")
    with pytest.raises(H41Error, match="no suman"):
        conn.parse_h41(bad)


def test_fuera_de_rango_plausible_se_rechaza():
    bad = TEXT.replace("Total assets (0) 6,737,773", "Total assets (0) 673")
    with pytest.raises(H41Error, match="rango"):
        conn.parse_h41(bad)


def test_miercoles_que_no_es_miercoles_se_rechaza():
    with pytest.raises(H41Error, match="miercoles"):
        conn.parse_h41(TEXT.replace("Wednesday Dec 2, 2026", "Wednesday Dec 3, 2026"))


def test_formato_desconocido_se_rechaza():
    with pytest.raises(H41Error):
        conn.parse_h41("pagina distinta")


def test_servicio_ok_con_formula_y_fecha():
    result = asyncio.run(svc.get_fed_liquidity(client=_client(), today=TODAY))
    assert result["status"] == "ok"
    by_id = {i["id"]: i for i in result["indicators"]}
    net = by_id["fed_liquidez_neta"]
    assert net["valor"] == 5_792_232
    assert net["periodo"] == "2026-12-02" and net["actualizado"] == "2026-12-03"
    assert "no es una cifra oficial" in net["nota"]
    from app.services.macro_source_registry import indicator_line

    assert "no es una cifra oficial" in indicator_line(net, english=False)
    assert by_id["fed_tga"]["valor"] == 944_665
    assert all(i["estado"] == "ok" and i["unidad"] == "millones de USD" for i in result["indicators"])


def test_servicio_desfasado_si_la_publicacion_es_vieja():
    result = asyncio.run(svc.get_fed_liquidity(client=_client(), today=date(2026, 12, 20)))
    assert result["status"] == "desfasado"
    assert all(i["estado"] == "desfasado" and i["aviso"] for i in result["indicators"])


def test_servicio_no_disponible_sin_cifras_si_http_falla():
    result = asyncio.run(svc.get_fed_liquidity(client=_client(status=503), today=TODAY))
    assert result["status"] == "unavailable"
    assert all(i["valor"] is None and i["estado"] == "no_disponible" for i in result["indicators"])


def test_servicio_no_disponible_si_el_formato_cambia():
    result = asyncio.run(svc.get_fed_liquidity(client=_client(body="<html>otra pagina</html>"), today=TODAY))
    assert result["status"] == "unavailable"
    assert [i["valor"] for i in result["indicators"]] == [None] * 4


def test_cache_evita_segunda_peticion():
    calls = {"n": 0}

    async def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, text=f"<p>{TEXT}</p>")

    client = FedH41Client(client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    clock = iter([100.0, 200.0, 100.0 + 3600.1])
    mono = lambda: next(clock)  # noqa: E731
    asyncio.run(svc.get_fed_liquidity(client=client, today=TODAY, monotonic=mono))
    asyncio.run(svc.get_fed_liquidity(client=client, today=TODAY, monotonic=mono))
    assert calls["n"] == 1
    svc.clear_cache()


def test_source_row_para_el_registro():
    result = asyncio.run(svc.get_fed_liquidity(client=_client(), today=TODAY))
    row = svc.source_row(result)
    assert row["id"] == "fed_h41" and row["periodo"] == "2026-12-02" and row["estado"] == "ok"
    assert row["actualizado"] == "2026-12-03"


def test_date_mismatch_between_tables_fails_closed():
    changed = TEXT.replace('Wednesday Dec 2, 2026 Change since Wednesday', 'Wednesday Nov 25, 2026 Change since Wednesday', 1)
    with pytest.raises(H41Error, match='tablas'):
        conn.parse_h41(changed)


def test_rounding_one_million_is_allowed():
    changed = TEXT.replace('Others 434 + 68 - 4,748 876', 'Others 434 + 68 - 4,748 875')
    assert conn.parse_h41(changed).rrp_others == 875


def test_future_publication_withholds_all_values():
    result = asyncio.run(svc.get_fed_liquidity(client=_client(), today=date(2026, 12, 2)))
    assert result['status'] == 'unavailable'
    assert all(i['valor'] is None for i in result['indicators'])


def test_direct_registry_route_with_no_effect_on_the_general_or_evidence_scope():
    from app.services.macro_source_registry import EVIDENCE_SOURCES, sources_for_question

    for question in ('¿Cuál es la liquidez neta de la Fed?', 'What is Fed net liquidity?', '¿Qué dice el H.4.1?'):
        assert [spec.id for spec in sources_for_question(question)] == ['fed_h41']
    assert 'fed_h41' not in [spec.id for spec in sources_for_question('Dame el contexto macro')]
    assert 'fed_h41' not in [spec.id for spec in EVIDENCE_SOURCES]


def test_http_route(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.routes.macro_calendar import router

    expected = asyncio.run(svc.get_fed_liquidity(client=_client(), today=TODAY))

    async def fake():
        return expected

    monkeypatch.setattr(svc, 'get_fed_liquidity', fake)
    app = FastAPI()
    app.include_router(router, prefix='/api/macro-calendar')
    response = TestClient(app).get('/api/macro-calendar/fed-liquidity')
    assert response.status_code == 200
    assert response.json() == expected


@pytest.mark.parametrize('table', ['t1', 't5'])
def test_one_table_without_expected_units_rejects_the_whole_snapshot(table):
    text = (FX.parent / f'h41_unidad_erronea_{table}.txt').read_text()
    with pytest.raises(H41Error, match='unidades'):
        conn.parse_h41(text)


@pytest.mark.parametrize('heading', [
    '1. Factors Affecting Reserve Balances of Depository Institutions (continued)',
    '5. Consolidated Statement of Condition of All Federal Reserve Banks (continued)',
])
def test_continued_header_must_also_declare_the_units(heading):
    changed = TEXT.replace(f'{heading} Millions of dollars', f'{heading} Unknown units', 1)
    assert changed != TEXT
    with pytest.raises(H41Error, match='unidades'):
        conn.parse_h41(changed)


def test_rrp_is_not_daily_allotment_in_api_or_cerebro():
    from app.services.macro_source_registry import indicator_line

    result = asyncio.run(svc.get_fed_liquidity(client=_client(), today=TODAY))
    by_id = {i['id']: i for i in result['indicators']}
    for key in ('fed_reverse_repo', 'fed_liquidez_neta'):
        row = by_id[key]
        assert 'No es la adjudicación diaria del programa ON RRP del NY Fed' in row['aviso']
        assert 'No es la adjudicación diaria del programa ON RRP del NY Fed' in indicator_line(row, english=False)


@pytest.mark.parametrize(('changed_url','mime','error'), [(False,'text/html; charset=utf-8',False),
                                                           (True,'text/html',True), (False,'text/plain',True)])
def test_default_transport_is_public_fetch_and_pins_final_source(monkeypatch, changed_url, mime, error):
    async def fake(url, *, timeout, max_bytes, headers):
        assert url == conn.URL and timeout == 15 and max_bytes == 2_000_000
        assert headers['Accept'] == 'text/html'
        return TEXT.encode(), mime, 'https://other.example.invalid/' if changed_url else url
    monkeypatch.setattr(conn, 'fetch_public_url_async', fake)
    request = FedH41Client().latest
    if error:
        with pytest.raises(H41Error, match='no verificable'):
            asyncio.run(request())
    else:
        assert asyncio.run(request()).total_assets == 6_737_773
