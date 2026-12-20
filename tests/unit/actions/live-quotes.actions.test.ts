import { beforeEach, describe, expect, it, vi } from 'vitest';

const { requireAuthenticatedUser, parseYahooQuote, cacheArgs } = vi.hoisted(() => ({
    requireAuthenticatedUser: vi.fn<(...args: any[]) => any>(async () => ({ id: 'user-1' })),
    parseYahooQuote: vi.fn<(...args: any[]) => any>(),
    cacheArgs: [] as unknown[][],
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser }));
vi.mock('@/lib/cache/memoryTTL', () => ({
    cachedFetch: (...args: unknown[]) => { cacheArgs.push(args); return (args[1] as () => Promise<unknown>)(); },
}));
vi.mock('@/lib/market/live-quotes', async (importOriginal) => ({
    ...await importOriginal<typeof import('@/lib/market/live-quotes')>(),
    LIVE_QUOTE_GROUPS: [
        { key: 'indices', specs: [{ symbol: '^GSPC' }, { symbol: '^IBEX' }] },
        { key: 'divisas', specs: [{ symbol: 'EURUSD=X' }, { symbol: 'EURGBP=X' }] },
    ],
    parseYahooQuote,
    yahooChartRequest: (symbol: string) => ({ url: `http://yahoo/${encodeURIComponent(symbol)}`, init: {} }),
}));

const fetchMock = vi.fn<(...args: any[]) => any>();
vi.stubGlobal('fetch', fetchMock);

import { getLiveMarketGroup } from '@/lib/actions/live-quotes.actions';

beforeEach(() => {
    vi.clearAllMocks();
    cacheArgs.length = 0;
});

describe('getLiveMarketGroup', () => {
    it('un símbolo caído llega null y no tumba los demás (N/D por fila)', async () => {
        fetchMock.mockImplementation(async (url: string) => {
            if (String(url).includes('GSPC')) return { ok: true, json: async () => ({ chart: { result: [{ meta: { regularMarketPrice: 6000 } }] } }) } as Response;
            return { ok: false } as Response; // IBEX y EURUSD caídos
        });
        parseYahooQuote.mockReturnValue({ price: 6000 });
        const result = await getLiveMarketGroup('indices' as never);
        // Bajo demanda: solo el grupo pedido; el otro ni se descarga.
        expect(result.groups).toHaveLength(1);
        expect(result.groups[0].key).toBe('indices');
        expect(result.groups[0].quotes[0]).toEqual({ price: 6000 });
        expect(result.groups[0].quotes[1]).toBeNull();
        expect(fetchMock).toHaveBeenCalledTimes(2);
        expect(fetchMock.mock.calls.some(([url]) => String(url).includes('EURUSD'))).toBe(false);
        expect(typeof result.fetchedAt).toBe('number');
    });

    it('fallo total lanza, no es una actualización válida', async () => {
        fetchMock.mockRejectedValue(new Error('timeout'));
        await expect(getLiveMarketGroup('indices' as never)).rejects.toThrow('live_quotes_unavailable');
    });

    it('respuesta sin meta -> parseYahooQuote recibe null y decide', async () => {
        fetchMock.mockResolvedValue({ ok: true, json: async () => ({ chart: { result: [] } }) } as unknown as Response);
        parseYahooQuote.mockReturnValue(null);
        await expect(getLiveMarketGroup('indices' as never)).rejects.toThrow('live_quotes_unavailable');
        expect(parseYahooQuote).toHaveBeenCalledWith(expect.objectContaining({ symbol: '^GSPC' }), null, expect.anything(), expect.any(Number));
    });

    it('usa la caché selectiva por grupo con TTL 25 (bajo el poll de 30 s)', async () => {
        fetchMock.mockResolvedValue({ ok: true, json: async () => ({ chart: { result: [{ meta: {} }] } }) } as unknown as Response);
        parseYahooQuote.mockReturnValue({ price: 6000 });
        await getLiveMarketGroup('indices' as never);
        await getLiveMarketGroup('divisas' as never);
        expect(cacheArgs[0][0]).toBe('live-markets:v4:indices');
        expect(cacheArgs[1][0]).toBe('live-markets:v4:divisas');
        expect(cacheArgs[0][2]).toBe(25);
        expect(cacheArgs[0][3]).toEqual({ staleSeconds: 600, waitForRefresh: false, refreshAheadRatio: 0.8 });
    });

    it('EUR/USD en Divisas es la referencia BCE (Frankfurter), nunca el intradía de Yahoo', async () => {
        const today = new Date().toISOString().slice(0, 10);
        fetchMock.mockImplementation(async (url: string) => {
            if (String(url).includes('api.frankfurter.dev')) {
                return { ok: true, json: async () => ({ date: today, base: 'EUR', quote: 'USD', rate: 1.0733 }) } as Response;
            }
            return { ok: true, json: async () => ({ chart: { result: [{ meta: { regularMarketPrice: 0.85 } }] } }) } as Response;
        });
        parseYahooQuote.mockReturnValue({ symbol: 'EURGBP=X', price: 0.85 });
        const result = await getLiveMarketGroup('divisas' as never);
        expect(result.groups[0].quotes[0]).toMatchObject({
            symbol: 'EURUSD=X', price: 1.0733, source: 'ecb-reference', referenceDate: today,
            change: null, changePercent: null,
        });
        const urls = fetchMock.mock.calls.map(([url]) => String(url));
        expect(urls.some((url) => url.includes('api.frankfurter.dev/v2/providers/ecb/rate/EUR/USD'))).toBe(true);
        expect(urls.some((url) => url.includes('yahoo') && url.includes('EURUSD'))).toBe(false);
    });

    it('sin referencia BCE, EUR/USD queda N/D y no se sustituye por Yahoo', async () => {
        fetchMock.mockImplementation(async (url: string) => {
            if (String(url).includes('api.frankfurter.dev')) return { ok: false } as Response;
            return { ok: true, json: async () => ({ chart: { result: [{ meta: { regularMarketPrice: 0.85 } }] } }) } as Response;
        });
        parseYahooQuote.mockReturnValue({ symbol: 'EURGBP=X', price: 0.85 });
        const result = await getLiveMarketGroup('divisas' as never);
        expect(result.groups[0].quotes[0]).toBeNull();
        expect(result.groups[0].quotes[1]).toMatchObject({ symbol: 'EURGBP=X' });
        expect(fetchMock.mock.calls.some(([url]) => String(url).includes('yahoo') && String(url).includes('EURUSD'))).toBe(false);
    });

    it('un grupo fuera del catálogo se rechaza sin tocar Yahoo', async () => {
        await expect(getLiveMarketGroup('cripto' as never)).rejects.toThrow('live_quotes_unknown_group');
        expect(fetchMock).not.toHaveBeenCalled();
        expect(cacheArgs).toHaveLength(0);
    });
});
