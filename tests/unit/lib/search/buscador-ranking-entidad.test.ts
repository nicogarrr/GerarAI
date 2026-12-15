// @vitest-environment node
/**
 * Buscador global (auditoría sobre 5ab72dc7): dos huecos que quedaban tras
 * #9042/#9074. (1) El impulso cartera/seguimiento/recientes pisaba la
 * relevancia textual: un homónimo tuyo que solo contenía el término de
 * pasada saltaba por delante de la empresa cuyo nombre es lo tecleado y
 * Enter lo abría. (2) La misma empresa en varios listados (MSFT, MSFT.MX,
 * MSFT.DE) contaba como varias empresas en «Empresas (n)».
 */
import { describe, expect, it } from 'vitest';

import { dedupeStocksBySymbol } from '@/lib/search/rank-search-results';
import { boostPriorityStocks } from '@/lib/search/recent-stocks';

const stock = (symbol: string, name: string) => ({ symbol, name });
const syms = (rows: { symbol: string }[]) => rows.map((row) => row.symbol);
const noPriority = { portfolio: new Set<string>(), watchlist: new Set<string>(), recents: [] };

describe('boostPriorityStocks: relevancia antes que prioridad personal', () => {
    it('«microsoft» abre con Microsoft aunque un valor en cartera contenga el término de pasada', () => {
        const rows = [
            stock('XMST', 'Fondo Xmicrosoftx Global'),
            stock('MSFT', 'Microsoft Corp'),
        ];
        const out = boostPriorityStocks(rows, 'microsoft', {
            portfolio: new Set(['XMST']), watchlist: new Set<string>(), recents: [],
        });
        expect(syms(out)).toEqual(['MSFT', 'XMST']);
    });

    it('dentro del mismo nivel de relevancia, lo tuyo sigue primero', () => {
        const rows = [
            stock('BBVA.MC', 'Banco Bilbao Vizcaya'),
            stock('SAN.MC', 'Banco Santander'),
        ];
        const out = boostPriorityStocks(rows, 'banco', {
            portfolio: new Set(['SAN.MC']), watchlist: new Set<string>(), recents: [],
        });
        expect(syms(out)).toEqual(['SAN.MC', 'BBVA.MC']);
    });

    it('el ticker exacto tecleado conserva el primer puesto aunque no sea tuyo', () => {
        const rows = [stock('SAN.MC', 'Banco Santander'), stock('SAN', 'Banco Santander')];
        const out = boostPriorityStocks(rows, 'san', {
            portfolio: new Set(['SAN.MC']), watchlist: new Set<string>(), recents: [],
        });
        expect(syms(out)).toEqual(['SAN', 'SAN.MC']);
    });

    it('sin relación textual en ninguna fila, manda la prioridad y luego el orden del proveedor', () => {
        const rows = [stock('AAPL', 'AAPL Corp'), stock('SAN', 'SAN Corp')];
        const out = boostPriorityStocks(rows, 'santander', {
            portfolio: new Set(['SAN']), watchlist: new Set<string>(), recents: [],
        });
        expect(syms(out)).toEqual(['SAN', 'AAPL']);
        expect(syms(boostPriorityStocks(rows, 'santander', noPriority))).toEqual(['AAPL', 'SAN']);
    });

    it('la relevancia no distingue tildes', () => {
        const rows = [
            stock('ZZZ', 'Contiene inversionx de pasada'),
            stock('INV', 'Inversión Global'),
        ];
        expect(syms(boostPriorityStocks(rows, 'inversión', noPriority))).toEqual(['INV', 'ZZZ']);
    });
});

describe('dedupeStocksBySymbol: una fila por empresa', () => {
    it('funde los listados de la misma empresa y conserva el primero (relevancia/mercado)', () => {
        const rows = [
            stock('MSFT', 'Microsoft Corp'),
            stock('MSFT.MX', 'Microsoft Corporation'),
            stock('MSFT.DE', 'MICROSOFT CORP.'),
            stock('AAPL', 'Apple Inc'),
        ];
        expect(syms(dedupeStocksBySymbol(rows))).toEqual(['MSFT', 'AAPL']);
    });

    it('si el listado exacto tecleado va primero, ese es el que queda', () => {
        const rows = [
            stock('SAN.MC', 'Banco Santander SA'),
            stock('SAN', 'Banco Santander'),
        ];
        expect(syms(dedupeStocksBySymbol(rows))).toEqual(['SAN.MC']);
    });

    it('no funde emisores distintos con el mismo ticker base', () => {
        const rows = [stock('ALM', 'Almonty Industries'), stock('ALM.MC', 'Almirall SA')];
        expect(syms(dedupeStocksBySymbol(rows))).toEqual(['ALM', 'ALM.MC']);
    });

    it('no funde clases de acciones, pero sí el mismo símbolo con otro separador', () => {
        const rows = [
            stock('BRK.A', 'Berkshire Hathaway Inc'),
            stock('BRK.B', 'Berkshire Hathaway Inc'),
            stock('BRK-B', 'Berkshire Hathaway Inc'),
        ];
        expect(syms(dedupeStocksBySymbol(rows))).toEqual(['BRK.A', 'BRK.B']);
    });

    it('sin nombre no se funde por entidad y las filas sin símbolo se descartan', () => {
        const rows = [
            { symbol: 'AAA' },
            { symbol: 'AAA.L' },
            { symbol: '  ', name: 'Sin símbolo' },
            stock('aaa', 'Duplicada por capitalización'),
        ];
        expect(syms(dedupeStocksBySymbol(rows))).toEqual(['AAA', 'AAA.L']);
    });
});
