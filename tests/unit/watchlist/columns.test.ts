import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

const ROOT = join(__dirname, '..', '..', '..');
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

describe('IAW-14 v2: los enlaces de ordenar/paginar no llevan cols', () => {
    it('un cols en el href nace obsoleto (la elección puede cambiar en cliente); la continuidad es del picker', () => {
        const src = readFileSync(join(ROOT, 'app/(root)/watchlist/page.tsx'), 'utf8');
        const sortHref = src.slice(src.indexOf('const sortHref'), src.indexOf('const pageHref'));
        const pageHref = src.slice(src.indexOf('const pageHref'), src.indexOf('const ariaSortFor'));
        expect(sortHref).not.toContain('cols=');
        expect(pageHref).not.toContain("params.set('cols'");
    });
});
