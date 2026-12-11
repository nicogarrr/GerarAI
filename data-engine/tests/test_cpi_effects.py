"""Official BLS files for November 2026, with synthetic contract regressions."""
from __future__ import annotations

import asyncio
import re
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from openpyxl import load_workbook

from app.services import bls_cpi_effects_service as svc
from app.services.connectors import bls_cpi_effects as conn
from app.services.connectors.bls import BlsError, BlsPoint

FX = Path(__file__).parent / 'fixtures/cpi_effects_2026_11'
XLSX = {n: (FX / f'bls-nov{n}.xlsx').read_bytes() for n in (6, 7)}
NOV = date(2026, 11, 1)
TODAY = date(2026, 12, 10)


@pytest.fixture(autouse=True)
def clear():
    svc.clear_cache()
    yield
    svc.clear_cache()


def altered(table, changes):
    book = load_workbook(BytesIO(XLSX[table]))
    for cell, value in changes.items():
        book.active[cell] = value
    out = BytesIO()
    book.save(out)
    book.close()
    return out.getvalue()


def test_official_bls_effects_not_the_rates_in_the_adjacent_column():
    assert conn.parse_effects(XLSX[6], NOV, 6) == dict(zip(
        ['food','energy','core','shelter'], map(Decimal,['0.07','-0.347','0.193','0.144']), strict=True))
    assert conn.parse_effects(XLSX[7], NOV, 7) == dict(zip(
        ['food','energy','core','shelter'], map(Decimal,['0.46','0.91','2.307','1.303']), strict=True))


@pytest.mark.parametrize(('table','changes','message'), [
    (6, {'B1': 'fake'}, 'tabla/mes'),
    (6, {'E5': 'Seasonally adjusted percent change'}, 'columna'),
    (7, {'E5': 'Seasonally adjusted effect on All Items\nNov. 2025-\nNov. 2026(1)'}, 'columna'),
    (7, {'E5': 'Unadjusted effect on All Items\nNov. 2024-\nNov. 2026(1)'}, 'columna'),
    (7, {'B10':'Food'}, 'duplicada'),
    (7, {'B9':'Other food'}, 'faltan'),
    (6, {'E9':'not numerical'}, 'no numérico'),
])
def test_changed_headers_cells_and_duplicate_rows_fail_closed(table, changes, message):
    with pytest.raises(conn.CpiEffectsError, match=message):
        conn.parse_effects(altered(table, changes), NOV, table)


def test_dashes_stay_missing_but_published_zero_stays_zero():
    got = conn.parse_effects(altered(6, {'E9':'–','E129':0}), NOV, 6)
    assert got['food'] is None and got['energy'] == 0


def test_bad_archive_oversized_or_wrong_month(monkeypatch):
    with pytest.raises(conn.CpiEffectsError, match='ilegible'):
        conn.parse_effects(b'not-xlsx', NOV, 6)
    with pytest.raises(conn.CpiEffectsError, match='tabla/mes'):
        conn.parse_effects(XLSX[6], date(2026,10,1), 6)
    with pytest.raises(conn.CpiEffectsError, match='límites'):
        conn.parse_effects(XLSX[6], NOV, 5)
    monkeypatch.setattr(conn, 'MAX_EXPANDED_BYTES', 32)
    with pytest.raises(conn.CpiEffectsError, match='expandido'):
        conn.parse_effects(XLSX[6], NOV, 6)


@pytest.mark.parametrize(('different_url','mime','bad'), [(False,conn.MIME,False), (True,conn.MIME,True), (False,'text/html',True)])
def test_public_fetch_fixed_source_and_mime(monkeypatch, different_url, mime, bad):
    async def fake(url, *, timeout, max_bytes):
        assert url == 'https://www.bls.gov/cpi/tables/supplemental-files/news-release-table6-202611.xlsx'
        assert timeout == 15 and max_bytes == conn.MAX_BYTES
        return XLSX[6], mime, 'https://other.example.invalid/' if different_url else url
    monkeypatch.setattr(conn, 'fetch_public_url_async', fake)
    if bad:
        with pytest.raises(conn.CpiEffectsError, match='no disponible'):
            asyncio.run(conn.BlsCpiEffectsClient().for_period(NOV, 6))
    else:
        assert asyncio.run(conn.BlsCpiEffectsClient().for_period(NOV, 6))['energy'] == Decimal('-0.347')


@pytest.mark.parametrize(('selected','missing','status'), [('2026-11', (), 'ok'), ('2026-11',(7,), 'partial'),
    ('2026-11',(6,7), 'unavailable'), ('2026-12', (), 'unavailable'), ('bad', (), 'unavailable'),
    ('0000-01', (), 'unavailable'), ('2026-08', (), 'desfasado'), ('2026-08', (7,), 'partial'), (None,(), 'unavailable')])
def test_service_uses_latest_published_month_and_caches_only_verified_tables(selected, missing, status):
    calls = []
    class BLS:
        async def series(self, series_ids, start, end):
            assert series_ids == ['CUUR0000SA0']
            if selected is None:
                raise BlsError('no data')
            return {'CUUR0000SA0':[BlsPoint(selected,336.04,False),BlsPoint('2026-12',None,False)]}
    class Tables:
        async def for_period(self, period, table):
            calls.append((period,table))
            assert period.isoformat()[:7] == selected
            if table in missing:
                raise conn.CpiEffectsError('no data')
            return conn.parse_effects(XLSX[table], NOV, table)
    async def run():
        first = await svc.get_cpi_effects(BLS(), Tables(), TODAY, lambda: 100)
        second = await svc.get_cpi_effects(BLS(), Tables(), TODAY, lambda: 200)
        assert first == second and first['status'] == status
        assert first['stale'] is (selected == '2026-08' if first['periodo'] else None)
        if status in ('ok','desfasado'):
            assert len(calls) == 2 and first['tables'][0]['ajuste_estacional'] and not first['tables'][1]['ajuste_estacional']
            assert first['tables'][0]['efectos_pp']['energy'] == '-0.347' and 'no se suman' in first['nota']
        elif first['periodo'] is None:
            assert not calls and first['tables'] == []
        else:
            assert len(calls) == 4
            assert first['tables'][1]['efectos_pp'] == {}
    asyncio.run(run())


def test_route(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.routes.macro_calendar import router

    async def fake():
        return {'status':'unavailable'}
    monkeypatch.setattr(svc,'get_cpi_effects',fake)
    app=FastAPI()
    app.include_router(router,prefix='/api/macro-calendar')
    response=TestClient(app).get('/api/macro-calendar/cpi-effects')
    assert response.status_code == 200 and response.json() == {'status':'unavailable'}


@pytest.mark.parametrize('bad_table', [6, 7])
def test_invalid_deferred_cell_only_blocks_its_own_table(monkeypatch, bad_table):
    bad_zip = BytesIO()
    filename = 'xl/worksheets/sheet1.xml'
    with ZipFile(BytesIO(XLSX[bad_table])) as original, ZipFile(bad_zip, 'w') as rewritten:
        for member in original.namelist():
            content = original.read(member)
            if member == filename:
                content, count = re.subn(rb'(<c\b[^>]*\br="E9"[^>]*><v>)[^<]+',
                                         rb'\g<1>not-a-number', content, count=1)
                assert count == 1
            rewritten.writestr(member, content)
    invalid = bad_zip.getvalue()
    # Read-only OpenPyXL accepts the workbook before decoding the cell on iteration.
    with BytesIO(invalid) as stream:
        book = load_workbook(stream, read_only=True, data_only=True)
        try:
            with pytest.raises(ValueError, match='not-a-number'):
                list(book.active.values)
        finally:
            book.close()

    class BLS:
        async def series(self, *_):
            return {'CUUR0000SA0': [BlsPoint('2026-11', 336.04, False)]}

    async def fetch(url, **_):
        table, = (n for n in (6, 7) if url == conn.file_url(NOV, n))
        return (invalid if table == bad_table else XLSX[table]), conn.MIME, url

    monkeypatch.setattr(conn, 'fetch_public_url_async', fetch)
    result = asyncio.run(svc.get_cpi_effects(bls=BLS(), today=TODAY))
    by_table = {record['tabla']: record for record in result['tables']}
    assert result['status'] == 'partial' and 'Cobertura parcial' in result['aviso']
    assert result['periodo'] == '2026-11'
    assert by_table[bad_table]['status'] == 'unavailable'
    assert by_table[bad_table]['efectos_pp'] == {} and by_table[bad_table]['aviso']
    good = by_table[7 if bad_table == 6 else 6]
    assert good['status'] == 'ok' and len(good['efectos_pp']) == 4
    assert good['efectos_pp']['energy'] == ('0.91' if bad_table == 6 else '-0.347')


# --- Synthetic header variants (NOT real BLS files). ------------------------
# Only the November 2026 files above are real BLS data. June/July/Sept headers
# below are SYNTHETIC, built from the abbreviation style assumed for BLS
# ("June", "July", "Sept."); live BLS availability and these exact headers
# remain unverified. Vintage/table guards must still reject any mismatch.
_ABBR = ['Jan.', 'Feb.', 'Mar.', 'Apr.', 'May', 'June', 'July', 'Aug.', 'Sept.', 'Oct.', 'Nov.', 'Dec.']
_FULL = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']


def synthetic(period, table, *, effect_override=None):
    from openpyxl import Workbook
    book = Workbook()
    ws = book.active
    horizon = '1-month' if table == 6 else '12-month'
    ws['B1'] = (f'Table {table}. Consumer Price Index for All Urban Consumers (CPI-U): U.S. city average, '
                f'by expenditure category, {_FULL[period.month - 1]} {period.year}, {horizon} analysis table')
    ws['B4'] = 'Expenditure category'
    if table == 6:
        earlier = date(period.year - (period.month == 1), (period.month - 2) % 12 + 1, 1)
        adjustment = 'Seasonally adjusted'
    else:
        earlier = date(period.year - 1, period.month, 1)
        adjustment = 'Unadjusted'
    ws['E5'] = effect_override or (f'{adjustment} effect on All Items\n{_ABBR[earlier.month - 1]} {earlier.year}-\n'
                                   f'{_ABBR[period.month - 1]} {period.year}(1)')
    for i, (name, value) in enumerate([('All items', '–'), ('Food', 0.1), ('Energy', -0.2),
                                       ('All items less food and energy', 0.3), ('Shelter', 0.4)]):
        ws.cell(8 + i, 2, name)
        ws.cell(8 + i, 5, value)
    out = BytesIO()
    book.save(out)
    book.close()
    return out.getvalue()


EXPECTED = {'food': Decimal('0.1'), 'energy': Decimal('-0.2'), 'core': Decimal('0.3'), 'shelter': Decimal('0.4')}


@pytest.mark.parametrize('table', [6, 7])
@pytest.mark.parametrize('month', range(1, 13))
def test_synthetic_header_variants_every_month(table, month):
    period = date(2026, month, 1)
    assert conn.parse_effects(synthetic(period, table), period, table) == EXPECTED


@pytest.mark.parametrize(('period', 'table', 'wrong'), [
    (date(2026, 7, 1), 6, 'Seasonally adjusted effect on All Items\nMay 2026-\nJuly 2026(1)'),    # wrong earlier month
    (date(2026, 7, 1), 6, 'Seasonally adjusted effect on All Items\nJune 2025-\nJuly 2026(1)'),   # wrong earlier year
    (date(2026, 7, 1), 6, 'Unadjusted effect on All Items\nJune 2026-\nJuly 2026(1)'),            # wrong adjustment
    (date(2026, 7, 1), 7, 'Unadjusted effect on All Items\nJuly 2025-\nJune 2026(1)'),            # wrong end month
    (date(2026, 6, 1), 7, 'Unadjusted effect on All Items\nJune 2025-\nJune 2025(1)'),            # wrong end year
    (date(2026, 9, 1), 6, 'Seasonally adjusted effect on All Items\nAug. 2026-\nSeptember 2026(1)'),  # no spelled-out September variant
])
def test_synthetic_variants_never_weaken_vintage_guards(period, table, wrong):
    with pytest.raises(conn.CpiEffectsError, match='columna'):
        conn.parse_effects(synthetic(period, table, effect_override=wrong), period, table)


def test_synthetic_june_header_is_not_accepted_as_another_month():
    with pytest.raises(conn.CpiEffectsError, match='tabla/mes'):
        conn.parse_effects(synthetic(date(2026, 6, 1), 6), date(2026, 7, 1), 6)


@pytest.mark.parametrize('payload', [
    {'status': 'REQUEST_SUCCEEDED', 'message': [], 'Results': {'series': None}},
    {'status': 'REQUEST_SUCCEEDED', 'message': [], 'Results': None},
    {'status': 'REQUEST_SUCCEEDED', 'message': [], 'Results': {'series': [None, 42]}},
    {'status': 'REQUEST_SUCCEEDED', 'message': [], 'Results': {'series': [{'seriesID': 'CUUR0000SA0', 'data': None}]}},
    {'status': 'REQUEST_SUCCEEDED', 'message': [], 'Results': {'series': [{'data': []}]}},
    {'status': 'REQUEST_SUCCEEDED', 'message': [], 'Results': {'series': [{'seriesID': 'CUUR0000SA0', 'data': [{'year': '2026', 'period': 'M11', 'value': '1.0', 'footnotes': 1}]}]}},
    {'status': 'REQUEST_SUCCEEDED', 'message': [], 'Results': {'series': [{'seriesID': 'CUUR0000SA0', 'data': [{'year': '2026', 'period': 'M11', 'value': '1.0', 'footnotes': 0}]}]}},
    {'status': 'REQUEST_SUCCEEDED', 'message': [], 'Results': {'series': [{'seriesID': 'CUUR0000SA0', 'data': [{'year': '2026', 'period': 'M11', 'value': '1.0', 'footnotes': False}]}]}},
    {'status': 'REQUEST_SUCCEEDED', 'message': [], 'Results': {'series': [{'seriesID': 'CUUR0000SA0', 'data': [{'year': '2026', 'period': 'M11', 'value': '1.0', 'footnotes': ''}]}]}},
    {'status': 'REQUEST_SUCCEEDED', 'message': [], 'Results': {'series': [{'seriesID': 'CUUR0000SA0', 'data': [{'year': '2026', 'period': 'M11', 'value': '1.0', 'footnotes': {}}]}]}},
])
def test_malformed_series_payload_is_bls_error_not_crash(payload):
    from app.services.connectors.bls import parse_series
    with pytest.raises(BlsError):
        parse_series(payload)


def test_route_series_null_returns_unavailable_not_500(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.routes.macro_calendar import router
    from app.services.connectors import bls as bls_mod
    from app.services.connectors.bls import parse_series

    async def series(self, series_ids, start, end):
        return parse_series({'status': 'REQUEST_SUCCEEDED', 'message': [], 'Results': {'series': None}})

    monkeypatch.setattr(bls_mod.BlsClient, 'series', series)
    app = FastAPI()
    app.include_router(router, prefix='/api/macro-calendar')
    response = TestClient(app).get('/api/macro-calendar/cpi-effects')
    assert response.status_code == 200
    body = response.json()
    assert body['status'] == 'unavailable' and body['periodo'] is None and body['tables'] == []


def test_concurrent_calls_share_one_upstream_attempt():
    calls = {'series': 0, 'tables': 0}

    class BLS:
        async def series(self, series_ids, start, end):
            calls['series'] += 1
            await asyncio.sleep(0.02)
            return {'CUUR0000SA0': [BlsPoint('2026-11', 336.04, False)]}

    class Tables:
        async def for_period(self, period, table):
            calls['tables'] += 1
            await asyncio.sleep(0.02)
            return conn.parse_effects(XLSX[table], NOV, table)

    async def run():
        results = await asyncio.gather(*[
            svc.get_cpi_effects(BLS(), Tables(), TODAY, lambda: 0) for _ in range(5)
        ])
        assert all(r['status'] == 'ok' for r in results)
        assert len({id(r) for r in results}) == 1
        assert calls == {'series': 1, 'tables': 2}
    asyncio.run(run())


def test_concurrent_failure_reaches_all_waiters_and_is_never_cached():
    attempts = {'series': 0}

    class BLS:
        async def series(self, series_ids, start, end):
            attempts['series'] += 1
            await asyncio.sleep(0.02)
            raise BlsError('down')

    async def run():
        results = await asyncio.gather(*[
            svc.get_cpi_effects(BLS(), None, TODAY, lambda: 0) for _ in range(5)
        ])
        assert all(r['status'] == 'unavailable' and r['periodo'] is None for r in results)
        assert attempts['series'] == 1
        retry = await svc.get_cpi_effects(BLS(), None, TODAY, lambda: 100)
        assert retry['status'] == 'unavailable' and attempts['series'] == 2
    asyncio.run(run())


def test_openapi_contract_includes_cpi_effects():
    import json
    spec = json.loads((Path(__file__).parent.parent / 'openapi.json').read_text())
    assert '/api/macro-calendar/cpi-effects' in spec['paths']


def test_clear_cache_during_flight_keeps_replacement_and_cache_clean():
    async def run():
        started = asyncio.Event()
        gate = asyncio.Event()
        calls = {'series': 0}

        class BLS:
            async def series(self, series_ids, start, end):
                calls['series'] += 1
                if calls['series'] == 1:
                    started.set()
                    await gate.wait()
                return {'CUUR0000SA0': [BlsPoint('2026-11', 336.04, False)]}

        class Tables:
            async def for_period(self, period, table):
                return conn.parse_effects(XLSX[table], NOV, table)

        first = asyncio.ensure_future(svc.get_cpi_effects(BLS(), Tables(), TODAY, lambda: 0))
        await started.wait()
        svc.clear_cache()
        second = asyncio.ensure_future(svc.get_cpi_effects(BLS(), Tables(), TODAY, lambda: 0))
        await asyncio.sleep(0.05)
        gate.set()
        r1, r2 = await asyncio.gather(first, second)
        assert r1['status'] == 'ok' and r2['status'] == 'ok'
        # El vuelo anterior no borró el reemplazo ni repoblo la caché: la
        # tercera llamada se sirve de la caché del vuelo nuevo, sin re-fetch.
        third = await svc.get_cpi_effects(BLS(), Tables(), TODAY, lambda: 1)
        assert third['status'] == 'ok' and calls['series'] == 2
    asyncio.run(run())
