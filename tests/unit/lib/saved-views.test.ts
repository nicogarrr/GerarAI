import { describe, expect, it } from 'vitest';

import {
    addSavedView,
    bestCompareIndices,
    compareHref,
    normalizeViewHref,
    parseSavedViews,
    removeSavedView,
    shareableViewUrl,
    type SavedView,
} from '@/lib/saved-views';

const view = (href: string, name = 'Vista'): SavedView => ({
    id: `watchlist:${href}`,
    name,
    scope: 'watchlist',
    href,
    createdAt: 1,
});

describe('normalizeViewHref', () => {
    it('ordena parámetros y quita vacíos y valores por defecto', () => {
        expect(normalizeViewHref('/watchlist', '?sort=pe&dir=desc&page=1&sector='))
            .toBe('/watchlist?dir=desc&sort=pe');
        expect(normalizeViewHref('/screener', '?vista=subidas')).toBe('/screener?vista=subidas');
        expect(normalizeViewHref('/inicio', '')).toBe('/inicio');
    });

    it('nunca deja viajar parámetros sensibles en el enlace compartido', () => {
        expect(normalizeViewHref('/comparador', '?symbols=AAPL,MSFT&token=abc&code=xyz'))
            .toBe('/comparador?symbols=AAPL%2CMSFT');
    });

    it('rechaza rutas fuera de las superficies con vistas guardables', () => {
        expect(normalizeViewHref('/settings', '?tab=ia')).toBeNull();
        expect(normalizeViewHref('//evil.example', '')).toBeNull();
    });
});

describe('vistas guardadas', () => {
    it('parsea solo vistas válidas de su ámbito y sin duplicar href', () => {
        const raw = JSON.stringify([
            view('/watchlist?dir=desc&sort=pe', 'PER bajo'),
            view('/watchlist?dir=desc&sort=pe', 'Duplicada'),
            { ...view('/settings'), scope: 'watchlist' },
            { ...view('/watchlist'), href: 'https://evil.example/watchlist' },
            'basura',
        ]);
        expect(parseSavedViews(raw).map((row) => row.name)).toEqual(['PER bajo']);
        expect(parseSavedViews('{no json')).toEqual([]);
        expect(parseSavedViews(null)).toEqual([]);
    });

    it('guardar la misma vista renombra en vez de duplicar, recientes primero', () => {
        const first = addSavedView([], view('/watchlist?sort=pe', 'A'));
        const second = addSavedView(first, view('/watchlist?sort=price', 'B'));
        const renamed = addSavedView(second, view('/watchlist?sort=pe', 'A2'));
        expect(renamed.map((row) => row.name)).toEqual(['A2', 'B']);
    });

    it('recorta a 12 por ámbito y borrar quita solo esa vista', () => {
        let views: SavedView[] = [];
        for (let i = 0; i < 15; i += 1) {
            views = addSavedView(views, view(`/watchlist?sort=s${i}`, `V${i}`));
        }
        expect(views).toHaveLength(12);
        expect(views[0].name).toBe('V14');
        expect(removeSavedView(views, views[0].id)).toHaveLength(11);
    });

    it('el enlace absoluto no duplica la barra del origen', () => {
        expect(shareableViewUrl('https://gerarai.es/', '/watchlist?sort=pe'))
            .toBe('https://gerarai.es/watchlist?sort=pe');
    });
});

describe('comparador multi-empresa', () => {
    it('href canónica sin duplicados y en el orden elegido', () => {
        expect(compareHref(['msft', 'AAPL', 'MSFT', ' '])).toBe('/comparador?symbols=MSFT%2CAAPL');
        expect(compareHref([])).toBe('/comparador');
    });

    it('marca la mejor celda solo con dos datos y ventaja real', () => {
        expect(bestCompareIndices([0.1, 0.3, null], 'higher')).toEqual([1]);
        expect(bestCompareIndices([0.2, 0.05, 0.1], 'lower')).toEqual([1]);
        expect(bestCompareIndices([0.3, 0.3, 0.1], 'higher')).toEqual([0, 1]);
        expect(bestCompareIndices([0.3, 0.3], 'higher')).toEqual([]);
        expect(bestCompareIndices([0.3, null], 'higher')).toEqual([]);
        expect(bestCompareIndices([Number.NaN, 1, 2], 'higher')).toEqual([2]);
    });
});
