import { afterEach, describe, expect, it, vi } from 'vitest';
import { HOME_SECTION_TIMEOUT_MS, isAlertsSection, isPortfolioSection, isThesisSection, isWatchlistSection, readHomeSection } from '@/lib/home/read-section';

const fallback = { tickers: null };
const read = (signal = new AbortController().signal) => readHomeSection('/api/home/thesis', isThesisSection, fallback, signal);

function respond(body: unknown, status = 200) {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(body, { status })));
}

describe('home section HTTP boundary', () => {
    afterEach(() => {
        vi.useRealTimers();
        vi.unstubAllGlobals();
    });

    it.each([{ tickers: [] }, { tickers: null }, { tickers: ['AAPL'] }])('keeps a valid thesis shape: $tickers', async (data) => {
        respond({ data, error: null });
        await expect(read()).resolves.toEqual({ data, error: null });
    });

    it.each([
        { data: { tickers: [4] }, error: null },
        { data: { tickers: [] }, error: 'ui.sectionError.nonexistent' },
        { data: { tickers: [] }, error: 'provider returned an internal error' },
        { data: { tickers: [] } },
        null,
    ])('rejects bad envelopes or nested data: %j', async (body) => {
        respond(body);
        await expect(read()).resolves.toEqual({ data: fallback, error: 'ui.sectionError.generic' });
    });

    it('rejects non-JSON without showing raw body', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('<html>proxy failure</html>')));
        await expect(read()).resolves.toEqual({ data: fallback, error: 'ui.sectionError.generic' });
    });

    it('translates known section or HTTP failure and never renders error data', async () => {
        respond({ data: { tickers: ['AAPL'] }, error: 'ui.sectionError.network' });
        await expect(read()).resolves.toEqual({ data: fallback, error: 'ui.sectionError.network' });
        respond({ data: { tickers: ['AAPL'] }, error: null }, 401);
        await expect(read()).resolves.toEqual({ data: fallback, error: 'ui.sectionError.session' });
    });

    it.each(['headers', 'body'])('times out while waiting for %s and aborts the request', async (phase) => {
        vi.useFakeTimers();
        let requestSignal: AbortSignal | undefined;
        const stalled = new Promise<never>(() => {});
        vi.stubGlobal('fetch', vi.fn((_url, init: RequestInit) => {
            requestSignal = init.signal!;
            return phase === 'headers' ? stalled : Promise.resolve({ ok: true, json: () => stalled });
        }));
        const result = read();
        await vi.advanceTimersByTimeAsync(HOME_SECTION_TIMEOUT_MS);
        await expect(result).resolves.toEqual({ data: fallback, error: 'ui.sectionError.timeout' });
        expect(requestSignal?.aborted).toBe(true);
        expect(vi.getTimerCount()).toBe(0);
    });

    it('reintenta una vez ante fallo transitorio si se pide; sesión y límite no', async () => {
        const retry = () => readHomeSection('/api/home/alerts', isAlertsSection,
            { rules: [], triggered: [] }, new AbortController().signal, { retryTransientOnce: true });
        const data = { rules: [], triggered: [] };
        const fetchMock = vi.fn()
            .mockResolvedValueOnce(Response.json({ data: null, error: 'ui.sectionError.timeout' }))
            .mockResolvedValueOnce(Response.json({ data, error: null }));
        vi.stubGlobal('fetch', fetchMock);
        await expect(retry()).resolves.toEqual({ data, error: null });
        expect(fetchMock).toHaveBeenCalledTimes(2);
        // Sin opt-in no hay segundo intento.
        fetchMock.mockClear();
        fetchMock.mockResolvedValue(Response.json({ data: null, error: 'ui.sectionError.server' }));
        await expect(readHomeSection('/api/home/alerts', isAlertsSection,
            { rules: [], triggered: [] }, new AbortController().signal))
            .resolves.toMatchObject({ error: 'ui.sectionError.server' });
        expect(fetchMock).toHaveBeenCalledTimes(1);
        // Sesión/límite: repetir no arregla nada.
        for (const error of ['ui.sectionError.session', 'ui.sectionError.rateLimit']) {
            fetchMock.mockClear();
            fetchMock.mockResolvedValue(Response.json({ data: null, error }));
            await expect(retry()).resolves.toMatchObject({ error });
            expect(fetchMock).toHaveBeenCalledTimes(1);
        }
    });

    it('clears the timer on a successful read and on account cleanup', async () => {
        vi.useFakeTimers();
        respond({ data: { tickers: [] }, error: null });
        await read();
        expect(vi.getTimerCount()).toBe(0);
        vi.stubGlobal('fetch', vi.fn(() => new Promise<never>(() => {})));
        const controller = new AbortController();
        const cancelled = read(controller.signal);
        controller.abort();
        await cancelled;
        expect(vi.getTimerCount()).toBe(0);
    });

    it('rejects malformed renderer rows, invalid totals, and an unusable watchlist', () => {
        const summary = { totalValue: 10, totalCost: 10, totalGain: 0, totalGainPercent: 0, equityValue: 10, cash: 0 };
        expect(isPortfolioSection({ ...summary, holdings: [] })).toBe(true);
        expect(isPortfolioSection({ ...summary, holdings: [null] })).toBe(false);
        expect(isAlertsSection({ rules: [{ _id: '1', symbol: 'AAPL', type: 'constructor', condition: {} }], total: 1, triggered: [] })).toBe(true);
        expect(isAlertsSection({ rules: [{ _id: '1', symbol: 'AAPL', type: 'news', condition: null }], total: 1, triggered: [] })).toBe(false);
        expect(isAlertsSection({ rules: [], total: -1, triggered: [] })).toBe(false);
        const triggered = { id: 1, title: 'Title', message: 'Body', severity: 'high', alert_type: 'filing', createdAt: '2026-01-01' };
        expect(isAlertsSection({ rules: [], triggered: [{ ...triggered, sourceUrl: 'https://example.com' }] })).toBe(true);
        expect(isAlertsSection({ rules: [], triggered: [{ ...triggered, companyName: 42 }] })).toBe(false);
        expect(isAlertsSection({ rules: [], triggered: [{ ...triggered, sourceUrl: 'file:///local' }] })).toBe(false);
        const channels = {
            inApp: { state: 'on', reason: 'on' },
            telegram: { state: 'off', reason: 'server' },
            email: { state: 'off', reason: 'server' },
            push: { state: 'off', reason: 'devices' },
            hasActiveOutbound: false, allKnown: true, typeOnlyApp: false,
        };
        expect(isAlertsSection({ rules: [], triggered: [], channels })).toBe(true);
        expect(isAlertsSection({ rules: [], triggered: [], channels: null })).toBe(true);
        expect(isAlertsSection({ rules: [], triggered: [], channels: { ...channels, telegram: { state: 'quizá', reason: 'server' } } })).toBe(false);
        // Conteo canónico compartido con campana/bandeja: válido,
        // ausente (caché vieja) o null; un desglose que no cuadra con
        // el total abierto invalida la sección, no se numera a medias.
        expect(isAlertsSection({ rules: [], triggered: [], openCount: { open: 4660, critical: 20, high: 54, medium: 2000, low: 1500, info: 1086 } })).toBe(true);
        expect(isAlertsSection({ rules: [], triggered: [], openCount: null })).toBe(true);
        expect(isAlertsSection({ rules: [], triggered: [] })).toBe(true);
        expect(isAlertsSection({ rules: [], triggered: [], openCount: { open: 3, critical: 20, high: 54, medium: 0, low: 0, info: 0 } })).toBe(false);
        expect(isAlertsSection({ rules: [], triggered: [], openCount: { open: -1, critical: 0, high: 0, medium: 0, low: 0, info: 0 } })).toBe(false);
        expect(isWatchlistSection({ unavailable: false, total: 1, items: [{ symbol: 'AAPL', name: 'Apple', price: null, currency: null, changePercent: null, priceKind: null, priceAsOf: null }] })).toBe(true);
        expect(isWatchlistSection({ unavailable: true, total: 0, items: [] })).toBe(false);
        expect(isWatchlistSection({ unavailable: false, total: 1, items: [{ symbol: 'AAPL', price: '123' }] })).toBe(false);
    });
});
