import { describe, expect, it } from 'vitest';

import { partitionWatchlistByData, sortWatchlistRows } from '@/lib/watchlist/sort-rows';

type Row = { symbol: string; price: number | null; pe: number | null };

const metric = (row: Row) => row.pe;
const symbols = (rows: Row[]) => rows.map((r) => r.symbol);

describe('sortWatchlistRows', () => {
    it('por símbolo conserva el orden alfabético aunque falte el precio', () => {
        const rows: Row[] = [
            { symbol: 'AAPL', price: 200, pe: 30 },
            { symbol: 'BABA', price: null, pe: null },
            { symbol: 'CSCO', price: 50, pe: 15 },
        ];
        expect(symbols(sortWatchlistRows(rows, 'symbol', 'asc', metric))).toEqual(['AAPL', 'BABA', 'CSCO']);
        expect(symbols(sortWatchlistRows([...rows].reverse(), 'symbol', 'desc', metric))).toEqual(['CSCO', 'BABA', 'AAPL']);
    });

    it('en «añadido» hunde las filas sin precio y respeta el resto del orden', () => {
        const rows: Row[] = [
            { symbol: 'NEW', price: null, pe: null },
            { symbol: 'MID', price: 10, pe: 5 },
            { symbol: 'OLD', price: 20, pe: 8 },
        ];
        expect(symbols(sortWatchlistRows(rows, 'added', 'desc', metric))).toEqual(['MID', 'OLD', 'NEW']);
    });

    it('por métrica deja los N/D al final en ambas direcciones', () => {
        const rows: Row[] = [
            { symbol: 'A', price: 1, pe: null },
            { symbol: 'B', price: 1, pe: 20 },
            { symbol: 'C', price: 1, pe: 10 },
        ];
        expect(symbols(sortWatchlistRows(rows, 'pe', 'asc', metric))).toEqual(['C', 'B', 'A']);
        expect(symbols(sortWatchlistRows(rows, 'pe', 'desc', metric))).toEqual(['B', 'C', 'A']);
    });

    it('no muta el array de entrada', () => {
        const rows: Row[] = [
            { symbol: 'X', price: null, pe: null },
            { symbol: 'Y', price: 1, pe: 1 },
        ];
        sortWatchlistRows(rows, 'added', 'desc', metric);
        expect(symbols(rows)).toEqual(['X', 'Y']);
    });
    it('métrica no finita ordena como N/D, al final en ambas direcciones', () => {
        const rows: Row[] = [
            { symbol: 'NAN', price: 1, pe: Number.NaN },
            { symbol: 'B', price: 1, pe: 20 },
            { symbol: 'INF', price: 1, pe: Number.POSITIVE_INFINITY },
            { symbol: 'C', price: 1, pe: 10 },
        ];
        // Los N/D entre sí se desempatan por símbolo, no por orden de entrada.
        expect(symbols(sortWatchlistRows(rows, 'pe', 'asc', metric))).toEqual(['C', 'B', 'INF', 'NAN']);
        expect(symbols(sortWatchlistRows(rows, 'pe', 'desc', metric))).toEqual(['B', 'C', 'INF', 'NAN']);
    });

    it('empates de métrica: mismo orden sea cual sea el orden de entrada', () => {
        const rows: Row[] = [
            { symbol: 'ZZZ', price: 1, pe: 10 },
            { symbol: 'AAA', price: 1, pe: 10 },
            { symbol: 'MMM', price: 1, pe: null },
            { symbol: 'BBB', price: 1, pe: null },
        ];
        const asc = symbols(sortWatchlistRows(rows, 'pe', 'asc', metric));
        expect(asc).toEqual(['AAA', 'ZZZ', 'BBB', 'MMM']);
        expect(symbols(sortWatchlistRows([...rows].reverse(), 'pe', 'asc', metric))).toEqual(asc);
        expect(symbols(sortWatchlistRows([...rows].reverse(), 'pe', 'desc', metric)))
            .toEqual(symbols(sortWatchlistRows(rows, 'pe', 'desc', metric)));
    });

    it('partición con/sin datos: estable y sin depender de tiempos de lectura', () => {
        const rows = [
            { symbol: 'NEW', done: false },
            { symbol: 'MID', done: true },
            { symbol: 'OLD', done: true },
            { symbol: 'SIN', done: false },
        ];
        const has = (r: (typeof rows)[number]) => r.done;
        expect(partitionWatchlistByData(rows, has).map((r) => r.symbol)).toEqual(['MID', 'OLD', 'NEW', 'SIN']);
        expect(partitionWatchlistByData(rows, has)).toEqual(partitionWatchlistByData(rows, has));
    });

    it('en «añadido» un precio cero/negativo/no finito se hunde como sin cotización', () => {
        const rows: Row[] = [
            { symbol: 'ZERO', price: 0, pe: 5 },
            { symbol: 'OK', price: 10, pe: 5 },
            { symbol: 'NEG', price: -3, pe: 5 },
        ];
        expect(symbols(sortWatchlistRows(rows, 'added', 'desc', metric))).toEqual(['OK', 'ZERO', 'NEG']);
    });
});
