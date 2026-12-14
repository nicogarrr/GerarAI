import { describe, expect, it } from 'vitest';

import {
    mergeSavedStocksLists,
    parseSavedStocksSpec,
    serializeSavedStocksSpec,
    stocksFromSymbols,
} from '@/lib/search/saved-stocks-spec';

describe('saved-stocks-spec (favoritos/recientes/comparador sincronizados)', () => {
    it('serializa y parsea la spec canónica', () => {
        const lists = { favorites: ['AAPL', 'MSFT'], recents: ['NVDA'], compare: ['AAPL', 'MSFT'] };
        expect(serializeSavedStocksSpec(lists)).toBe('v1|F:AAPL,MSFT|R:NVDA|C:AAPL,MSFT');
        expect(parseSavedStocksSpec('v1|F:AAPL,MSFT|R:NVDA|C:AAPL,MSFT')).toEqual(lists);
        expect(parseSavedStocksSpec('v1|F:|R:|C:')).toEqual({ favorites: [], recents: [], compare: [] });
    });

    it('rechaza specs ilegibles o no canónicas', () => {
        expect(parseSavedStocksSpec(null)).toBeNull();
        expect(parseSavedStocksSpec('AAPL,MSFT')).toBeNull();
        expect(parseSavedStocksSpec('v1|F:aapl|R:|C:')).toBeNull(); // no canónica
        expect(parseSavedStocksSpec('v1|F:AAPL,AAPL|R:|C:')).toBeNull(); // duplicado
        expect(parseSavedStocksSpec('v1|F:../../etc|R:|C:')).toBeNull();
        expect(parseSavedStocksSpec(`v1|F:${'A'.repeat(400)}|R:|C:`)).toBeNull();
    });

    it('acota cada lista a su máximo al serializar', () => {
        const many = Array.from({ length: 20 }, (_, i) => `S${i}`);
        const spec = serializeSavedStocksSpec({ favorites: many, recents: many, compare: many });
        const parsed = parseSavedStocksSpec(spec);
        expect(parsed?.favorites).toHaveLength(12);
        expect(parsed?.recents).toHaveLength(8);
        expect(parsed?.compare).toHaveLength(4);
    });

    it('fusiona local primero y cuenta después, sin duplicar', () => {
        const merged = mergeSavedStocksLists(
            { favorites: ['MSFT'], recents: [], compare: ['AAPL'] },
            { favorites: ['AAPL', 'MSFT'], recents: ['NVDA'], compare: ['MSFT', 'AAPL'] },
        );
        expect(merged).toEqual({
            favorites: ['MSFT', 'AAPL'],
            recents: ['NVDA'],
            compare: ['AAPL', 'MSFT'],
        });
    });

    it('conserva el nombre local conocido y no inventa el desconocido', () => {
        const rows = stocksFromSymbols(['AAPL', 'ZZZ'], [
            { symbol: 'AAPL', name: 'Apple', exchange: 'NASDAQ', type: 'Common Stock' },
        ]);
        expect(rows[0].name).toBe('Apple');
        expect(rows[1]).toEqual({ symbol: 'ZZZ', name: 'ZZZ', exchange: '', type: 'Common Stock' });
    });
});
