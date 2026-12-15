import { describe, expect, it } from 'vitest';
import { parseWatchlistColumns, serializeWatchlistColumns, watchlistColumnsCss } from '@/lib/watchlist/columns';

describe('columnas de la watchlist', () => {
    it('sanea URL/storage: conocidas, sin duplicados, orden canónico', () => {
        expect(parseWatchlistColumns('pe,price,pe,inventada')).toEqual(['price', 'pe']);
        expect(parseWatchlistColumns('')).toBeNull();
        expect(parseWatchlistColumns('inventada')).toBeNull();
        expect(serializeWatchlistColumns(['pe', 'price'])).toBe('price,pe');
    });

    it('el CSS solo oculta las no elegidas dentro de la tabla', () => {
        const css = watchlistColumnsCss(['price', 'pe']);
        expect(css).toContain('#watchlist-detalles [data-col="change"]');
        expect(css).not.toContain('[data-col="price"]');
        expect(watchlistColumnsCss(['price', 'fairValue', 'change', 'ret1m', 'ret1y', 'range52w', 'marketCap', 'pe', 'analyst', 'earnings'])).toBe('');
    });
});
