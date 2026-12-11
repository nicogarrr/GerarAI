import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

// Fetchers cliente de las lecturas migradas de server actions a route
// handlers GET (inicio paralelo): URL exacta, contrato {data, error} y
// degradación (lanzar o {status:'error'}, nunca inventar datos).

import { fetchHomeAttention } from '@/lib/home/home-attention-fetch';
import { fetchHoldingSignals } from '@/lib/portfolio/holding-signals-fetch';
import { fetchPopularStocks } from '@/lib/search/popular-stocks-fetch';

const fetchMock = vi.fn();
vi.stubGlobal('fetch', fetchMock);

const jsonResponse = (body: unknown, status = 200) =>
    new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });

beforeEach(() => fetchMock.mockReset());
afterEach(() => vi.restoreAllMocks());

describe('fetchHomeAttention', () => {
    it('pide GET /api/home/attention y devuelve data', async () => {
        const state = { thesis: { unavailable: false, items: [] }, dca: { unavailable: false, items: [] } };
        fetchMock.mockResolvedValue(jsonResponse({ data: state, error: null }));
        expect(await fetchHomeAttention()).toEqual(state);
        expect(fetchMock).toHaveBeenCalledWith('/api/home/attention', expect.objectContaining({ cache: 'no-store' }));
    });

    it('aplica un plazo de 20 s y aborta un GET de Atención que no responde', async () => {
        vi.useFakeTimers();
        const timeout = vi.spyOn(AbortSignal, 'timeout').mockImplementation((ms) => {
            const controller = new AbortController();
            setTimeout(() => controller.abort(new DOMException('timeout', 'TimeoutError')), ms);
            return controller.signal;
        });
        fetchMock.mockImplementationOnce((_input: string, { signal }: { signal: AbortSignal }) => new Promise((_, reject) => {
            signal.addEventListener('abort', () => reject(signal.reason), { once: true });
        })).mockResolvedValue(jsonResponse({}));
        try {
            const request = fetchHomeAttention();
            const rejected = expect(request).rejects.toMatchObject({ name: 'TimeoutError' });
            expect(timeout).toHaveBeenCalledExactlyOnceWith(20_000);
            await vi.advanceTimersByTimeAsync(19_999);
            expect(fetchMock.mock.calls[0][1].signal.aborted).toBe(false);
            await vi.advanceTimersByTimeAsync(1);
            await rejected;
        } finally {
            vi.useRealTimers();
        }
    });

    it('error de sección o HTTP lanza (la tarjeta degrada a no-disponible con reintento)', async () => {
        fetchMock.mockResolvedValueOnce(jsonResponse({ data: null, error: 'ui.sectionError.network' }));
        await expect(fetchHomeAttention()).rejects.toThrow();
        fetchMock.mockResolvedValueOnce(jsonResponse({}, 500));
        await expect(fetchHomeAttention()).rejects.toThrow();
    });
});

describe('fetchHoldingSignals', () => {
    it('pide GET /api/home/holding-signals con los símbolos codificados y devuelve data', async () => {
        const signals = { fairValues: { KO: { fairValue: 70 } }, dca: null };
        fetchMock.mockResolvedValue(jsonResponse({ data: signals, error: null }));
        expect(await fetchHoldingSignals(['KO', 'CGEO.L'])).toEqual(signals);
        const url = fetchMock.mock.calls[0][0] as string;
        expect(url.startsWith('/api/home/holding-signals?')).toBe(true);
        expect(decodeURIComponent(url)).toContain('symbols=KO,CGEO.L');
    });

    it('BRK/B viaja codificado en la query: symbols=BRK%2FB', async () => {
        fetchMock.mockResolvedValue(jsonResponse({ data: { fairValues: {}, dca: null }, error: null }));
        await fetchHoldingSignals(['BRK/B']);
        const url = fetchMock.mock.calls[0][0] as string;
        expect(url).toContain('symbols=BRK%2FB');
        expect(url).not.toContain('BRK/B');
    });

    it('error de sección o HTTP lanza (el hook degrada a señales vacías)', async () => {
        fetchMock.mockResolvedValueOnce(jsonResponse({ data: null, error: 'ui.sectionError.server' }));
        await expect(fetchHoldingSignals(['KO'])).rejects.toThrow();
        fetchMock.mockResolvedValueOnce(jsonResponse({}, 401));
        await expect(fetchHoldingSignals(['KO'])).rejects.toThrow();
    });
});

describe('fetchPopularStocks', () => {
    it('pide GET /api/search/popular y devuelve el resultado ok', async () => {
        const result = { status: 'ok', stocks: [{ symbol: 'AAPL' }] };
        fetchMock.mockResolvedValue(jsonResponse({ data: result, error: null }));
        expect(await fetchPopularStocks()).toEqual(result);
        expect(fetchMock).toHaveBeenCalledWith('/api/search/popular', expect.objectContaining({ cache: 'no-store' }));
    });

    it('HTTP no-ok, error de sección o red caída: {status:error}, nunca lanza', async () => {
        fetchMock.mockResolvedValueOnce(jsonResponse({}, 500));
        await expect(fetchPopularStocks()).resolves.toEqual({ status: 'error' });
        fetchMock.mockResolvedValueOnce(jsonResponse({ data: null, error: 'ui.sectionError.server' }));
        await expect(fetchPopularStocks()).resolves.toEqual({ status: 'error' });
        fetchMock.mockRejectedValueOnce(new Error('offline'));
        await expect(fetchPopularStocks()).resolves.toEqual({ status: 'error' });
    });
});
