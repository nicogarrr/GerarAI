"""SOFR and official PRATES observations captured on December 10, 2026."""
from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import httpx
import pytest

from app.services import sofr_iorb_service as svc
from app.services.connectors import fed_iorb as conn
from app.services.connectors.nyfed_sofr import NyfedClient, NyfedError

FX = Path(__file__).parent / 'fixtures/iorb_2026_12_10'
XML = (FX / 'iorb.xml').read_text()
SOFR = (FX / 'sofr.json').read_bytes()
DEC9 = date(2026, 12, 9)
DEC10 = date(2026, 12, 10)


def package(xml=XML, filename='PRATES_data.xml'):
    buffer = BytesIO()
    with ZipFile(buffer, 'w') as archive:
        archive.writestr(filename, xml)
    return buffer.getvalue()


@pytest.fixture(autouse=True)
def clear():
    svc.clear_cache()
    yield
    svc.clear_cache()


def test_exact_dates_and_series():
    blob = package()
    assert conn.parse_iorb_zip(blob, DEC9) == Decimal('3.90')
    assert conn.parse_iorb_zip(blob, DEC10) == Decimal('4.15')
    assert conn.parse_iorb_zip(blob, date(2026, 12, 11)) is None


@pytest.mark.parametrize('blob', [b'invalid zip', package('<html>bad'), package(filename='wrong.xml'),
                                  package(XML.replace('SERIES_NAME="RESBM_N.D" UNIT="Percent"','SERIES_NAME="RESBM_N.D" UNIT="BasisPoints"')),
                                  package(XML.replace('OBS_VALUE="4.15" TIME_PERIOD="2026-12-10"', 'OBS_VALUE="nan" TIME_PERIOD="2026-12-10"')),
                                  package(XML.replace('OBS_VALUE="4.15" TIME_PERIOD="2026-12-10"', 'OBS_VALUE="?" TIME_PERIOD="2026-12-10"')),
                                  package(XML.replace('OBS_STATUS="A" OBS_VALUE="4.15"','OBS_STATUS="M" OBS_VALUE="4.15"'))])
def test_invalid_or_unverifiable_package(blob):
    with pytest.raises(conn.IorbError):
        conn.parse_iorb_zip(blob, DEC10)


def test_reject_oversized_package(monkeypatch):
    blob = package()
    monkeypatch.setattr(conn, 'MAX_ZIP', len(blob) - 1)
    with pytest.raises(conn.IorbError, match='límite'):
        conn.parse_iorb_zip(blob, DEC9)
    monkeypatch.setattr(conn, 'MAX_ZIP', len(blob))
    monkeypatch.setattr(conn, 'MAX_XML', 4)
    with pytest.raises(conn.IorbError, match='demasiado grande'):
        conn.parse_iorb_zip(blob, DEC9)


@pytest.mark.parametrize(('content_type','retarget','error'), [('application/x-zip-compressed',False,False),
                                                                ('text/html',False,True),
                                                                ('application/zip',True,True)])
def test_default_public_fetch_checks_response(monkeypatch, content_type, retarget, error):
    async def fetch(url, *, timeout, max_bytes):
        assert url == conn.URL and timeout == 15 and max_bytes == conn.MAX_ZIP
        return package(), content_type, 'https://other.example.invalid/' if retarget else url
    monkeypatch.setattr(conn, 'fetch_public_url_async', fetch)
    if error:
        with pytest.raises(conn.IorbError):
            asyncio.run(conn.IorbClient().for_date(DEC9))
    else:
        assert asyncio.run(conn.IorbClient().for_date(DEC9)) == Decimal('3.90')


def test_real_sofr_is_matched_with_iorb_same_day_not_the_latest():
    async def go():
        calls = []
        def mock(req):
            calls.append(req)
            if req.url.host == 'www.federalreserve.gov':
                return httpx.Response(200, content=package())
            return httpx.Response(200, content=SOFR)
        async with httpx.AsyncClient(transport=httpx.MockTransport(mock)) as c:
            first = await svc.get_sofr_iorb(NyfedClient(c), conn.IorbClient(c), DEC10, monotonic=lambda: 100)
            second = await svc.get_sofr_iorb(NyfedClient(c), conn.IorbClient(c), DEC10, monotonic=lambda: 200)
        assert len(calls) == 2 and first == second
        assert (first['status'], first['periodo'], first['sofr_pct'], first['iorb_pct']) == ('ok','2026-12-09','3.91','3.90')
        assert Decimal(first['diferencial_pb']) == 1
        assert first['atribucion'] == svc.AVISO_NYFED_EN and first['aviso_dtcc'] == svc.AVISO_DTCC_EN
        assert 'no es un tipo oficial' in first['nota']
    asyncio.run(go())


@pytest.mark.parametrize(('fake_date','fake_rate','rate','expected'), [(None, 3.91, '3.90','unavailable'),
    (date(2026, 12, 11), 3.91, '3.90','unavailable'), (DEC9, None, '3.90','unavailable'),
    (DEC9, float('inf'), '3.90','unavailable'), (DEC9, 3.91, None,'unavailable'),
    (DEC9, None, None,'unavailable'), (date(2026, 11, 19), 3.85, '3.90','desfasado')])
def test_service_unavailable_or_stale(fake_date,fake_rate,rate,expected):
    class NY:
        async def latest_sofr(self, _today):
            return fake_date, fake_rate
    class Board:
        async def for_date(self, date_requested):
            assert date_requested == fake_date
            return Decimal(rate) if rate else None
    result = asyncio.run(svc.get_sofr_iorb(NY(),Board(),DEC10))
    assert result['status'] == expected and result['aviso']
    if expected == 'unavailable':
        assert all(result[x] is None for x in ('sofr_pct','iorb_pct','diferencial_pb','periodo'))
    else:
        assert Decimal(result['diferencial_pb']) == -5


def test_service_upstream_error():
    class NY:
        async def latest_sofr(self, _today):
            raise NyfedError('unavailable')
    assert asyncio.run(svc.get_sofr_iorb(NY(), today=DEC10))['status'] == 'unavailable'


def test_route(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.routes.macro_calendar import router

    async def fake():
        return {'status':'unavailable'}
    monkeypatch.setattr(svc,'get_sofr_iorb',fake)
    app=FastAPI()
    app.include_router(router,prefix='/api/macro-calendar')
    got=TestClient(app).get('/api/macro-calendar/sofr-iorb')
    assert got.status_code == 200 and got.json() == {'status':'unavailable'}
