import { describe, expect, it } from 'vitest';
import {
    RESEARCH_INDEX_PAGE_SIZE,
    compareResearchIndexRows,
    filterResearchIndex,
    filterResearchIndexScope,
    firstSearchParam,
    paginateResearchIndex,
    parseIndexPage,
    parseResearchIndexScope,
    parseResearchIndexSort,
    researchIndexHref,
    researchIndexShowsControls,
    sortResearchIndex,
    type ResearchIndexSortable,
} from '@/lib/research/index-filter';

const items = [{ ticker: 'AAPL', name: 'Apple Inc' }, { ticker: 'MSFT', name: 'Microsoft' }, { ticker: 'AMZN', name: undefined as unknown as string }];

describe('filterResearchIndex', () => {
    it('sin consulta devuelve todo; filtra por ticker o nombre sin mayúsculas', () => {
        expect(filterResearchIndex(items, '   ')).toBe(items);
        expect(filterResearchIndex(items, 'micro').map(i => i.ticker)).toEqual(['MSFT']);
        expect(filterResearchIndex(items, ' aa').map(i => i.ticker)).toEqual(['AAPL']);
    });
    it('nombre ausente no rompe el filtro', () => {
        expect(filterResearchIndex(items, 'amzn')).toHaveLength(1);
        expect(filterResearchIndex(items, 'zzz')).toEqual([]);
    });
});

describe('ámbito del índice', () => {
    const portfolioTickers = new Set(['COST']);
    const watchlistTickers = new Set(['NFLX']);
    const valuableTickers = new Set(['AAPL']);
    const context = { portfolioTickers, watchlistTickers, valuableTickers };

    it('«Mis empresas» = cartera + watchlist, normalizando tickers', () => {
        expect(filterResearchIndexScope(items, 'mine', context).map(i => i.ticker)).toEqual([]);
        expect(filterResearchIndexScope([...items, { ticker: 'cost', name: 'Costco' }, { ticker: 'nflx', name: 'Netflix' }], 'mine', context).map(i => i.ticker)).toEqual(['cost', 'nflx']);
        expect(filterResearchIndexScope(items, 'all', context)).toBe(items);
    });

    it('«Valorables» usa solo el conjunto clasificado; nunca afirma por ausencia', () => {
        expect(filterResearchIndexScope(items, 'valuable', context).map(i => i.ticker)).toEqual(['AAPL']);
        expect(filterResearchIndexScope(items, 'valuable', { ...context, valuableTickers: new Set() })).toEqual([]);
    });
});

describe('orden del índice', () => {
    const row = (ticker: string, relevance: number, marginValue: number | null, rating: string | null, coverage: number | null): ResearchIndexSortable => ({
        ticker, relevance, marginValue, rating, coverage,
    });
    const rows = [
        row('Z', 0, 0.25, 'hold', 40),
        row('A', 1, null, null, null),
        row('M', 2, 0.10, 'attractive', 90),
        row('B', 3, -0.05, 'sell', 70),
        row('C', 4, 0.40, null, 10),
    ];

    it('relevancia: orden histórico y desempate por ticker', () => {
        expect(sortResearchIndex(rows, 'relevance').map(r => r.ticker)).toEqual(['Z', 'A', 'M', 'B', 'C']);
        expect(rows.map(r => r.ticker)).toEqual(['Z', 'A', 'M', 'B', 'C']);
    });

    it('margen: mayor primero y los ausentes al final', () => {
        expect(sortResearchIndex(rows, 'margin').map(r => r.ticker)).toEqual(['C', 'Z', 'M', 'B', 'A']);
    });

    it('valoración: rating primero y margen como desempate, sin inventar posiciones', () => {
        expect(sortResearchIndex(rows, 'valuation').map(r => r.ticker)).toEqual(['M', 'Z', 'B', 'C', 'A']);
    });

    it('cobertura: score mayor primero y los ausentes al final', () => {
        expect(sortResearchIndex(rows, 'coverage').map(r => r.ticker)).toEqual(['M', 'B', 'Z', 'C', 'A']);
    });

    it('el comparador es estable con valores ausentes', () => {
        expect(compareResearchIndexRows(row('A', 0, null, null, null), row('B', 1, 0.1, null, null), 'margin')).toBeGreaterThan(0);
    });
});

describe('paginateResearchIndex', () => {
    const rows = Array.from({ length: 95 }, (_, i) => i);
    it('tamaño de página por defecto y límites de página', () => {
        const p1 = paginateResearchIndex(rows, 1);
        expect(p1).toMatchObject({ page: 1, pages: 5, total: 95, from: 1, to: RESEARCH_INDEX_PAGE_SIZE });
        const last = paginateResearchIndex(rows, 99);
        expect(last).toMatchObject({ page: 5, from: 81, to: 95 });
        expect(last.rows).toHaveLength(15);
        expect(paginateResearchIndex(rows, -4).page).toBe(1);
    });
    it('vacío: una página, from/to 0', () => {
        expect(paginateResearchIndex([], 5)).toEqual({ rows: [], page: 1, pages: 1, total: 0, from: 0, to: 0 });
    });
});

describe('parámetros de búsqueda', () => {
    it('firstSearchParam toma el primero de un array y vacío si no es texto', () => {
        expect(firstSearchParam(['A', 'B'])).toBe('A');
        expect(firstSearchParam(undefined)).toBe('');
        expect(firstSearchParam([])).toBe('');
        expect(firstSearchParam('x')).toBe('x');
    });
    it('parseIndexPage cae a 1 con basura, 0, negativos; trunca decimales', () => {
        expect(parseIndexPage(undefined)).toBe(1);
        expect(parseIndexPage('abc')).toBe(1);
        expect(parseIndexPage('0')).toBe(1);
        expect(parseIndexPage('-3')).toBe(1);
        expect(parseIndexPage('Infinity')).toBe(1);
        expect(parseIndexPage('2.9')).toBe(2);
    });
    it('parseResearchIndexScope cae a «mine» con basura y acepta los tres ámbitos', () => {
        expect(parseResearchIndexScope(undefined)).toBe('mine');
        expect(parseResearchIndexScope('nope')).toBe('mine');
        expect(parseResearchIndexScope('VALUABLE')).toBe('valuable');
        expect(parseResearchIndexScope('all')).toBe('all');
    });
    it('parseResearchIndexSort cae a relevancia con basura y acepta los cuatro órdenes', () => {
        expect(parseResearchIndexSort(undefined)).toBe('relevance');
        expect(parseResearchIndexSort('nope')).toBe('relevance');
        expect(parseResearchIndexSort('margin')).toBe('margin');
        expect(parseResearchIndexSort('valuation')).toBe('valuation');
        expect(parseResearchIndexSort('coverage')).toBe('coverage');
    });
    it('ámbito vacío sin búsqueda no pinta buscador ni orden; con búsqueda o empresas sí', () => {
        // 0 en «Mis empresas»/«Valorables»: solo pestañas + estado vacío.
        expect(researchIndexShowsControls(0, '')).toBe(false);
        expect(researchIndexShowsControls(0, '   ')).toBe(false);
        // Búsqueda activa: controles para corregirla/quitarla.
        expect(researchIndexShowsControls(0, 'aapl')).toBe(true);
        // Ámbito con empresas, haya o no coincidencias con la búsqueda.
        expect(researchIndexShowsControls(3, '')).toBe(true);
        expect(researchIndexShowsControls(3, 'zzz')).toBe(true);
    });
    it('researchIndexHref conserva filtro, ámbito y orden y escapa', () => {
        expect(researchIndexHref('', 1)).toBe('/research');
        expect(researchIndexHref(' a b&c ', 1)).toBe('/research?q=a+b%26c');
        expect(researchIndexHref('', 3)).toBe('/research?page=3');
        expect(researchIndexHref('x', 2)).toBe('/research?q=x&page=2');
        expect(researchIndexHref('', 1, 'all', 'margin')).toBe('/research?scope=all&sort=margin');
        expect(researchIndexHref('x', 2, 'valuable', 'coverage')).toBe('/research?q=x&scope=valuable&sort=coverage&page=2');
    });
});
