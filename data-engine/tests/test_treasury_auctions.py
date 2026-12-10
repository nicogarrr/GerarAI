"""Real TreasuryDirect results captured December 10, 2026, subset of fields."""
from __future__ import annotations

import asyncio
import copy
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from app.services import treasury_auctions_service as svc
from app.services.connectors.treasurydirect_auctions import (
    TreasuryAuctionError,
    TreasuryAuctionsClient,
    parse_auctions,
)

FX = Path(__file__).parent / 'fixtures/treasury_auctions_2026_12_10'
ROWS = json.loads((FX / 'completed.json').read_text())
TODAY = date(2026, 12, 10)


@pytest.fixture(autouse=True)
def clear():
    svc.clear_cache()
    yield
    svc.clear_cache()


def test_actual_report_keeps_cusip_date_and_honest_rate_type():
    result = parse_auctions(ROWS, TODAY)
    assert len(result) == 11
    by = {row.cusip: row for row in result}
    for cusip, rate, label, cover in (
        ('912797WP8', '4.175', 'investment_rate', '2.92'),
        ('912797WY9', '4.286', 'investment_rate', '2.53'),
        ('912810UY2', '5.300', 'high_yield', '2.57'),
    ):
        row = by[cusip]
        assert row.auction_date == TODAY
        assert (row.rate, row.rate_kind, row.bid_to_cover) == (Decimal(rate), label, Decimal(cover))
    assert result == sorted(result, key=lambda r: (r.auction_date, r.cusip), reverse=True)


def test_real_tips_and_floating_rate_notes_keep_distinct_types():
    rows = json.loads((FX / 'tips_frn.json').read_text())
    result = parse_auctions(rows, date(2026, 11, 25))
    assert [(r.rate, r.rate_kind) for r in result] == [
        (Decimal('0.050'), 'high_discount_margin'), (Decimal('2.903'), 'high_real_yield'),
    ]


def test_future_old_and_announcement_rows_fail_closed():
    def override(**patch):
        return {**ROWS[0], **patch}
    rows = [ROWS[1], override(competitiveAuctionCloseDate='2027-01-01'),
            override(competitiveAuctionCloseDate='2025-12-10'), override(competitiveAuctionCloseDate='bad'),
            override(treasuryAuctionResultsPressReleaseFileName='A_20261210_2.pdf'), override(cusip='INVALID'),
            override(securityType='Fake'), override(securityTerm=''), None]
    assert [r.cusip for r in parse_auctions(rows, TODAY)] == [ROWS[1]['cusip']]
    with pytest.raises(TreasuryAuctionError, match='ventana'):
        parse_auctions(rows[1:], TODAY)
    with pytest.raises(TreasuryAuctionError, match='formato'):
        parse_auctions({'data': ROWS}, TODAY)
    assert parse_auctions([], TODAY) == []


@pytest.mark.parametrize('raw', [None, 'null', '', 'nan', 'garbled', True, -1.3])
def test_absent_or_bad_numbers_never_turn_into_zero(raw):
    row = {**ROWS[0], 'investmentRate': raw, 'bidToCoverRatio': '0', 'offeringAmount': '-1'}
    out = parse_auctions([row], TODAY)[0]
    assert out.rate is None and out.bid_to_cover is None and out.offering_amount is None


def test_competitive_results_filename_date_must_match():
    row = {**ROWS[0], 'treasuryAuctionResultsPressReleaseFileName': 'R_20261209_2.pdf'}
    with pytest.raises(TreasuryAuctionError, match='documento'):
        parse_auctions([row], TODAY)


def test_identical_duplicates_are_deduplicated_and_conflicting_ones_rejected():
    assert len(parse_auctions([ROWS[0], copy.deepcopy(ROWS[0])], TODAY)) == 1
    with pytest.raises(TreasuryAuctionError, match='incompatibles'):
        parse_auctions([ROWS[0], {**ROWS[0], 'investmentRate': '9.99'}], TODAY)


@pytest.mark.parametrize(('status_code', 'body', 'expected'), [(200, ROWS, 'ok'), (200, [], 'sin_datos'),
                                                              (404, {}, 'unavailable'), (200, {}, 'unavailable')])
def test_client_service_cache_and_failure(status_code, body, expected):
    requests = []

    async def go():
        def mock(req):
            requests.append(req)
            return httpx.Response(status_code, json=body)

        async with httpx.AsyncClient(transport=httpx.MockTransport(mock)) as c:
            client = TreasuryAuctionsClient(c)
            get = lambda: svc.get_treasury_auctions(client, TODAY, monotonic=lambda: 25)  # noqa: E731
            result = await get()
            assert result['status'] == expected
            assert dict(requests[0].url.params) == {
                'format': 'json', 'days': '7',
            }
            assert bool(result['auctions']) == (expected == 'ok')
            if expected == 'ok':
                assert result['auctions'][0]['fecha_subasta'] == '2026-12-10'
                assert result['auctions'][0]['tasa_porcentaje'] == '5.300'
            assert await get() == result
            assert len(requests) == (2 if expected == 'unavailable' else 1)

    asyncio.run(go())


def test_http_route(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.routes.macro_calendar import router

    async def fake():
        return {'status': 'sin_datos', 'auctions': []}
    monkeypatch.setattr(svc, 'get_treasury_auctions', fake)
    app = FastAPI()
    app.include_router(router, prefix='/api/macro-calendar')
    result = TestClient(app).get('/api/macro-calendar/treasury-auctions')
    assert result.status_code == 200 and result.json()['status'] == 'sin_datos'


@pytest.mark.parametrize(('changed_url','mime','error'), [(False,'application/json; charset=utf-8',False),
                                                           (True,'application/json',True), (False,'text/html',True)])
def test_default_transport_is_public_fetch_and_pins_final_source(monkeypatch, changed_url, mime, error):
    from app.services.connectors import treasurydirect_auctions as conn

    async def fake(url, *, timeout, max_bytes, headers):
        assert url == f'{conn.URL}?format=json&days=7' and timeout == 15 and max_bytes == 1_000_000
        assert headers['Accept'] == 'application/json'
        return json.dumps(ROWS).encode(), mime, 'https://other.example.invalid/' if changed_url else url
    monkeypatch.setattr(conn, 'fetch_public_url_async', fake)
    if error:
        with pytest.raises(TreasuryAuctionError, match='no disponible'):
            asyncio.run(TreasuryAuctionsClient().latest(TODAY))
    else:
        assert len(asyncio.run(TreasuryAuctionsClient().latest(TODAY))) == 11
