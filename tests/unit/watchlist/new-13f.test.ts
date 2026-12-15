import { describe, expect, it } from 'vitest';

import { mapNewPositions, rowsWith13fData, type WatchlistNew13fItem } from '@/lib/watchlist/new-13f';

const noDataItem = (ticker: string): WatchlistNew13fItem => ({
    ticker,
    status: 'ok',
    period: '2026-09-30',
    new_positions: { status: 'sin_datos', count: null, value_known_count: null, top_by_shares: [], top_by_value: [] },
});

const okItem = (ticker: string): WatchlistNew13fItem => ({
    ticker,
    status: 'ok',
    period: '2026-09-30',
    new_positions: {
        status: 'ok',
        count: 2,
        value_known_count: 2,
        top_by_shares: [{ cik: '1', name: 'Fondo A', shares: 10, value_usd: 100 }],
        top_by_value: [],
    },
});

const countOnlyItem = (ticker: string): WatchlistNew13fItem => ({
    ticker,
    status: 'ok',
    period: '2026-09-30',
    new_positions: { status: 'sin_detalle', count: 3, value_known_count: null, top_by_shares: [], top_by_value: [] },
});

describe('rowsWith13fData (auditoría 7, hallazgo 12)', () => {
    it('descarta las filas sin datos y conserva las que tienen conteo o detalle', () => {
        const rows = [noDataItem('AAA'), okItem('BBB'), countOnlyItem('CCC')].map((item) => mapNewPositions(item.ticker, item));
        expect(rowsWith13fData(rows).map((row) => row.ticker)).toEqual(['BBB', 'CCC']);
    });

    it('quita las filas cuando todos los tickers están sin datos', () => {
        const rows = [noDataItem('AAA'), noDataItem('BBB')].map((item) => mapNewPositions(item.ticker, item));
        expect(rowsWith13fData(rows)).toHaveLength(0);
    });
});

describe('mapNewPositions: duplicados y conteo (13F)', () => {
    it('un fondo duplicado por CIK cuenta una vez y no infla el total mostrado', () => {
        const item: WatchlistNew13fItem = {
            ticker: 'AAA', status: 'ok', period: '2026-09-30',
            new_positions: {
                status: 'ok', count: 2, value_known_count: 2,
                top_by_shares: [
                    { cik: '1', name: 'Fondo A', shares: 10, value_usd: 100 },
                    { cik: '1', name: 'Fondo A', shares: 10, value_usd: 100 },
                    { cik: '2', name: 'Fondo B', shares: 5, value_usd: 50 },
                ],
                top_by_value: [],
            },
        };
        const row = mapNewPositions('AAA', item);
        expect(row.topNew.map((r) => r.id)).toEqual(['1', '2']);
        expect(row.topTotalShares).toBe(15);
        expect(row.countNew).toBe(2);
    });

    it('nunca muestra más fondos que el conteo declarado', () => {
        const item: WatchlistNew13fItem = {
            ticker: 'AAA', status: 'ok', period: '2026-09-30',
            new_positions: {
                status: 'ok', count: 1, value_known_count: 1,
                top_by_shares: [
                    { cik: '1', name: 'Fondo A', shares: 10, value_usd: 100 },
                    { cik: '2', name: 'Fondo B', shares: 5, value_usd: 50 },
                ],
                top_by_value: [],
            },
        };
        expect(mapNewPositions('AAA', item).topNew).toHaveLength(1);
    });
});
