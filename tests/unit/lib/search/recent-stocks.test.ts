import { describe, expect, it } from 'vitest';
import {
    addRecentStock,
    boostPriorityStocks,
    clearRecentStocks,
    loadRecentStocks,
    parseRecentStocks,
    saveRecentStock,
    type RecentStock,
} from '@/lib/search/recent-stocks';

const stock = (symbol: string): RecentStock => ({
    symbol, name: `${symbol} Corp`, exchange: 'NASDAQ', type: 'Common Stock',
});

describe('recientes del buscador', () => {
    it('parsea, deduplica por símbolo y acota a 8', () => {
        const raw = JSON.stringify([
            stock('san'), stock('SAN'), stock('AAPL'),
            ...Array.from({ length: 10 }, (_, i) => stock(`T${i}`)),
            { name: 'sin símbolo' }, 'basura', null,
        ]);
        const parsed = parseRecentStocks(raw);
        expect(parsed.map((r) => r.symbol)).toEqual(
            ['SAN', 'AAPL', 'T0', 'T1', 'T2', 'T3', 'T4', 'T5'],
        );
        expect(parseRecentStocks('no-json')).toEqual([]);
        expect(parseRecentStocks(null)).toEqual([]);
    });

    it('añadir pone delante sin duplicar', () => {
        const list = addRecentStock([stock('AAPL'), stock('MSFT')], stock('MSFT'));
        expect(list.map((r) => r.symbol)).toEqual(['MSFT', 'AAPL']);
    });

    it('guarda y carga en el almacenamiento dado; un fallo no rompe', () => {
        const data = new Map<string, string>();
        const storage = {
            getItem: (k: string) => data.get(k) ?? null,
            setItem: (k: string, v: string) => { data.set(k, v); },
        };
        saveRecentStock(stock('NVDA'), storage);
        saveRecentStock(stock('SAN'), storage);
        expect(loadRecentStocks(storage).map((r) => r.symbol)).toEqual(['SAN', 'NVDA']);
        const broken = {
            getItem: () => { throw new Error('bloqueado'); },
            setItem: () => { throw new Error('bloqueado'); },
        };
        expect(loadRecentStocks(broken)).toEqual([]);
        expect(saveRecentStock(stock('AAPL'), broken).map((r) => r.symbol)).toEqual(['AAPL']);
    });
});

describe('borrar recientes', () => {
    it('vacía la lista guardada sin tocar otras claves', () => {
        const data = new Map<string, string>();
        const storage = {
            getItem: (k: string) => data.get(k) ?? null,
            setItem: (k: string, v: string) => { data.set(k, v); },
            removeItem: (k: string) => { data.delete(k); },
        };
        saveRecentStock(stock('NVDA'), storage);
        expect(clearRecentStocks(storage)).toEqual([]);
        expect(loadRecentStocks(storage)).toEqual([]);
    });
});

describe('boostPriorityStocks: lo tuyo primero', () => {
    const priority = {
        portfolio: new Set(['SAN']),
        watchlist: new Set(['IBE']),
        recents: ['TEF'],
    };
    const rows = ['AAPL', 'TEF', 'MSFT', 'IBE', 'SAN'].map((symbol) => ({ symbol }));

    it('cartera > seguimiento > reciente > resto, estable', () => {
        expect(boostPriorityStocks(rows, 'santander', priority).map((r) => r.symbol))
            .toEqual(['SAN', 'IBE', 'TEF', 'AAPL', 'MSFT']);
    });

    it('el ticker exacto tecleado conserva el primer puesto (Enter)', () => {
        expect(boostPriorityStocks(rows, 'aapl', priority).map((r) => r.symbol))
            .toEqual(['AAPL', 'SAN', 'IBE', 'TEF', 'MSFT']);
    });

    it('favorito va tras seguimiento y antes que reciente', () => {
        const withFavorites = { ...priority, favorites: ['MSFT'] };
        expect(boostPriorityStocks(rows, 'santander', withFavorites).map((r) => r.symbol))
            .toEqual(['SAN', 'IBE', 'MSFT', 'TEF', 'AAPL']);
    });

    it('la empresa exacta gana a lo tuyo que solo contiene el término', () => {
        const named = [
            { symbol: 'FOR', name: 'Forestar Group' },
            { symbol: 'F', name: 'Ford Motor Co' },
        ];
        const mine = { portfolio: new Set(['FOR']), watchlist: new Set<string>(), recents: [] };
        expect(boostPriorityStocks(named, 'ford', mine).map((r) => r.symbol))
            .toEqual(['F', 'FOR']);
        // Con acentos: «telefónica» encuentra Telefonica aunque lo tuyo sea otro.
        const accented = [
            { symbol: 'TEF', name: 'Telefonica SA' },
            { symbol: 'SAN', name: 'Banco Santander SA' },
        ];
        expect(boostPriorityStocks(accented, 'telefónica', priority).map((r) => r.symbol))
            .toEqual(['TEF', 'SAN']);
    });

    it('sin prioridad no reordena nada', () => {
        const none = { portfolio: new Set<string>(), watchlist: new Set<string>(), recents: [] };
        expect(boostPriorityStocks(rows, 'x', none).map((r) => r.symbol))
            .toEqual(['AAPL', 'TEF', 'MSFT', 'IBE', 'SAN']);
    });
});
