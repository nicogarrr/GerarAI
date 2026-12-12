import { beforeEach, describe, expect, it, vi } from 'vitest';

// Fetchers cliente de las lecturas de las listas migradas de server actions
// a route handlers GET: URL exacta con parámetros codificados (BRK/B incluido),
// contrato {data, error} y degradación por lanzo (requestCache/batchedSymbol
// reintentan en la próxima ráfaga, como cuando la action rechazaba).

import { fetchExtendedQuotes } from '@/lib/market/extended-quotes-fetch';
import { fetchListingAnalystTargetsBatch } from '@/lib/market/analyst-targets-fetch';

const fetchMock = vi.fn();
vi.stubGlobal('fetch', fetchMock);

const jsonResponse = (body: unknown, status = 200) =>
    new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });

beforeEach(() => fetchMock.mockReset());

describe('fetchExtendedQuotes', () => {
    it('pide GET con los símbolos y devuelve el mapa', async () => {
        const quotes = { KO: { price: 61.2 }, PEP: null };
        fetchMock.mockResolvedValue(jsonResponse({ data: quotes, error: null }));
        expect(await fetchExtendedQuotes(['KO', 'PEP'])).toEqual(quotes);
        const url = fetchMock.mock.calls[0][0] as string;
        // A15: plazo cliente acotado (sin signal, la promesa cacheada por
        // requestCache nunca resolvía ni reintentaba si Next/proxy colgaba).
        expect(fetchMock.mock.calls[0][1]).toEqual(expect.objectContaining({ cache: 'no-store', signal: expect.any(AbortSignal) }));
        expect(url.startsWith('/api/market/extended-quotes?')).toBe(true);
        expect(decodeURIComponent(url)).toContain('symbols=KO,PEP');
    });

    it('BRK/B viaja codificado en la query: symbols=BRK%2FB', async () => {
        fetchMock.mockResolvedValue(jsonResponse({ data: {}, error: null }));
        await fetchExtendedQuotes(['BRK/B']);
        const url = fetchMock.mock.calls[0][0] as string;
        expect(url).toContain('symbols=BRK%2FB');
        expect(url).not.toContain('BRK/B');
    });

    it('error de sección o HTTP lanza (la línea no pinta nada, como antes)', async () => {
        fetchMock.mockResolvedValueOnce(jsonResponse({ data: null, error: 'ui.sectionError.network' }));
        await expect(fetchExtendedQuotes(['KO'])).rejects.toThrow();
        fetchMock.mockResolvedValueOnce(jsonResponse({}, 500));
        await expect(fetchExtendedQuotes(['KO'])).rejects.toThrow();
    });
});

describe('fetchListingAnalystTargetsBatch', () => {
    it('pide GET con items SYM:QUOTE y devuelve el mapa con las mismas claves', async () => {
        const targets = { 'KO:': { status: 'available', mean: 70 }, 'CGEO.L:CGEO.L': null };
        fetchMock.mockResolvedValue(jsonResponse({ data: targets, error: null }));
        expect(await fetchListingAnalystTargetsBatch([
            { symbol: 'KO', quoteSymbol: undefined },
            { symbol: 'CGEO.L', quoteSymbol: 'CGEO.L' },
        ])).toEqual(targets);
        const url = fetchMock.mock.calls[0][0] as string;
        expect(url.startsWith('/api/market/analyst-targets?')).toBe(true);
        expect(decodeURIComponent(url)).toContain('items=KO:,CGEO.L:CGEO.L');
    });

    it('BRK/B viaja codificado en la query: items=BRK%2FB%3A', async () => {
        fetchMock.mockResolvedValue(jsonResponse({ data: {}, error: null }));
        await fetchListingAnalystTargetsBatch([{ symbol: 'BRK/B' }]);
        const url = fetchMock.mock.calls[0][0] as string;
        expect(url).not.toContain('BRK/B');
        expect(decodeURIComponent(url)).toContain('items=BRK/B:');
    });

    it('error de sección o HTTP lanza (la línea pinta N/D, como antes)', async () => {
        fetchMock.mockResolvedValueOnce(jsonResponse({ data: null, error: 'ui.sectionError.server' }));
        await expect(fetchListingAnalystTargetsBatch([{ symbol: 'KO' }])).rejects.toThrow();
        fetchMock.mockResolvedValueOnce(jsonResponse({}, 401));
        await expect(fetchListingAnalystTargetsBatch([{ symbol: 'KO' }])).rejects.toThrow();
    });
});
