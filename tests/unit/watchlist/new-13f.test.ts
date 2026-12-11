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

    it('vacía la lista cuando todos los tickers están sin datos: la sección se oculta', () => {
        const rows = [noDataItem('AAA'), noDataItem('BBB')].map((item) => mapNewPositions(item.ticker, item));
        expect(rowsWith13fData(rows)).toHaveLength(0);
    });
});
