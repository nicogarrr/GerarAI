import { beforeEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({
    researchRequest: vi.fn(),
    requireAuthenticatedUser: vi.fn(),
    invalidate: vi.fn(),
    revalidatePath: vi.fn(),
    getResearchCompanyBasics: vi.fn(),
}));
vi.mock('next/cache', () => ({ revalidatePath: m.revalidatePath }));
vi.mock('@/lib/research/client', () => ({ researchRequest: m.researchRequest, jsonBody: JSON.stringify }));
vi.mock('@/lib/cache/requestCache', () => ({ requestCache: { invalidate: m.invalidate } }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: m.requireAuthenticatedUser }));
vi.mock('@/lib/actions/finnhub.actions', () => ({ getStockQuote: vi.fn(), getStockValuationBasics: vi.fn() }));
vi.mock('@/lib/actions/market-workspace.actions', () => ({ getResearchCompanyBasics: m.getResearchCompanyBasics }));

import { AppError } from '@/lib/types/errors';
import {
    addToWatchlist,
    addToWatchlistCanonical,
    getWatchlist,
    getWatchlistEntryData,
    getWatchlistMonitor,
    getWatchlistState,
    removeFromWatchlist,
} from '@/lib/actions/watchlist.actions';
import { WATCHLIST_METRICS_CONCURRENCY, WATCHLIST_METRICS_TIMEOUT_MS, WATCHLIST_MONITOR_ATTEMPT_TIMEOUT_MS, WATCHLIST_MONITOR_TIMEOUT_MS } from '@/lib/watchlist/read-budget';

beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(console, 'error').mockImplementation(() => {});
    m.requireAuthenticatedUser.mockResolvedValue({ id: 'tenant-w' });
});

describe('getWatchlistState', () => {
    it('mapea las entradas del backend con su fecha de alta', async () => {
        m.researchRequest.mockResolvedValueOnce([
            { symbol: 'AAPL', created_at: '2026-10-01T10:00:00Z', analysis: { status: 'ready' } },
        ]);
        const state = await getWatchlistState();
        expect(m.researchRequest).toHaveBeenCalledWith('/api/watchlist');
        expect(state.unavailable).toBe(false);
        expect(state.items).toHaveLength(1);
        expect(state.items[0].symbol).toBe('AAPL');
        expect(state.items[0].addedAt.toISOString()).toBe('2026-10-01T10:00:00.000Z');
        expect(state.items[0].analysis).toEqual({ status: 'ready' });
    });

    it('una respuesta que no es lista es «no disponible», no una watchlist vacía (F386)', async () => {
        m.requireAuthenticatedUser.mockResolvedValueOnce({ id: 'sin-copia' });
        m.researchRequest.mockResolvedValueOnce({ detail: 'boom' });
        expect(await getWatchlistState()).toEqual({ items: [], unavailable: true, stale: false });
    });

    it('un fallo del backend o de la sesión es «no disponible»', async () => {
        m.requireAuthenticatedUser.mockResolvedValueOnce({ id: 'sin-lectura' });
        m.researchRequest.mockRejectedValueOnce(new AppError('down', 'RESEARCH_API_ERROR', 503));
        expect(await getWatchlistState()).toEqual({ items: [], unavailable: true, stale: false });
        m.requireAuthenticatedUser.mockRejectedValueOnce(new AppError('no session', 'AUTH_ERROR', 401));
        expect(await getWatchlistState()).toEqual({ items: [], unavailable: true, stale: false });
    });

    it('una watchlist vacía de verdad está disponible', async () => {
        m.researchRequest.mockResolvedValueOnce([]);
        expect(await getWatchlistState()).toEqual({ items: [], unavailable: false, stale: false });
        m.researchRequest.mockResolvedValueOnce([{ symbol: 'MSFT', created_at: '2026-01-02T00:00:00Z' }]);
        expect((await getWatchlist()).map((i) => i.symbol)).toEqual(['MSFT']);
    });
});

describe('addToWatchlist', () => {
    it('envía el símbolo en mayúsculas, invalida la caché del usuario y revalida las páginas', async () => {
        m.researchRequest.mockResolvedValueOnce({});
        const result = await addToWatchlist('vod.l', 'Vodafone');
        expect(result).toEqual({ success: true });
        expect(m.researchRequest).toHaveBeenCalledWith('/api/watchlist', {
            method: 'POST',
            body: JSON.stringify({ symbol: 'VOD.L', company: 'Vodafone' }),
        });
        expect(m.invalidate).toHaveBeenCalledWith('watchlist:tenant-w');
        expect(m.revalidatePath).toHaveBeenCalledWith('/watchlist');
        expect(m.revalidatePath).toHaveBeenCalledWith('/research/VOD.L');
    });

    it('sin empresa no manda el campo company', async () => {
        m.researchRequest.mockResolvedValueOnce({});
        await addToWatchlist('mc.pa');
        expect(m.researchRequest).toHaveBeenCalledWith('/api/watchlist', expect.objectContaining({
            body: JSON.stringify({ symbol: 'MC.PA' }),
        }));
    });

    it('un duplicado devuelve el código y el mensaje para el toast, sin invalidar nada', async () => {
        m.researchRequest.mockRejectedValueOnce(new AppError('dup', 'DUPLICATE_ERROR', 409));
        const result = await addToWatchlist('AAPL');
        expect(result).toEqual({ success: false, code: 'duplicate', message: 'Ya sigues este ticker.' });
        expect(m.invalidate).not.toHaveBeenCalled();
        expect(m.revalidatePath).not.toHaveBeenCalled();
    });

    it('el motor caído es «offline» (el toast ofrece Reintentar)', async () => {
        m.researchRequest.mockRejectedValueOnce(new AppError('down', 'RESEARCH_API_ERROR', 502));
        const result = await addToWatchlist('AAPL');
        expect(result.success).toBe(false);
        expect(result.code).toBe('offline');
    });
});

describe('addToWatchlistCanonical', () => {
    it('guarda el ticker canónico del master (SAN.MC -> SAN) con su nombre', async () => {
        m.getResearchCompanyBasics.mockResolvedValueOnce({ ticker: 'san', name: 'Banco Santander' });
        m.researchRequest.mockResolvedValueOnce({});
        expect(await addToWatchlistCanonical(' san.mc ')).toEqual({ success: true, canonicalSymbol: 'SAN' });
        expect(m.getResearchCompanyBasics).toHaveBeenCalledWith('SAN.MC');
        expect(m.researchRequest).toHaveBeenCalledWith('/api/watchlist', expect.objectContaining({
            body: JSON.stringify({ symbol: 'SAN', company: 'Banco Santander' }),
        }));
    });

    it('un duplicado indica el símbolo que ya figura en la lista, no el alias', async () => {
        m.getResearchCompanyBasics.mockResolvedValueOnce({ ticker: 'san', name: 'Banco Santander' });
        m.researchRequest.mockRejectedValueOnce(new AppError('dup', 'DUPLICATE_ERROR', 409));
        expect(await addToWatchlistCanonical('SAN.MC')).toMatchObject({
            success: false, code: 'duplicate', canonicalSymbol: 'SAN',
        });
        expect(m.researchRequest).toHaveBeenCalledTimes(1);
        expect(m.invalidate).not.toHaveBeenCalled();
    });

    it('un error recuperable no confirma un símbolo como seguido', async () => {
        m.getResearchCompanyBasics.mockResolvedValueOnce({ ticker: 'SAN' });
        m.researchRequest.mockRejectedValueOnce(new AppError('down', 'RESEARCH_API_ERROR', 502));
        const result = await addToWatchlistCanonical('SAN.MC');
        expect(result).toMatchObject({ success: false, code: 'offline' });
        expect(result).not.toHaveProperty('canonicalSymbol');
    });

    it('si el master no conoce el símbolo usa el literal normalizado y respeta la empresa dada', async () => {
        m.getResearchCompanyBasics.mockResolvedValueOnce(null);
        m.researchRequest.mockResolvedValueOnce({});
        expect(await addToWatchlistCanonical('xyz.l', 'XYZ plc')).toEqual({ success: true, canonicalSymbol: 'XYZ.L' });
        expect(m.researchRequest).toHaveBeenCalledWith('/api/watchlist', expect.objectContaining({
            body: JSON.stringify({ symbol: 'XYZ.L', company: 'XYZ plc' }),
        }));
    });
});

describe('removeFromWatchlist', () => {
    it('codifica el símbolo en la ruta y revalida', async () => {
        m.researchRequest.mockResolvedValueOnce(undefined);
        expect(await removeFromWatchlist('BRK.B')).toEqual({ success: true });
        expect(m.researchRequest).toHaveBeenCalledWith('/api/watchlist/BRK.B', { method: 'DELETE' });
        m.researchRequest.mockResolvedValueOnce(undefined);
        await removeFromWatchlist('A/B');
        expect(m.researchRequest).toHaveBeenLastCalledWith('/api/watchlist/A%2FB', { method: 'DELETE' });
        expect(m.invalidate).toHaveBeenCalledWith('watchlist:tenant-w');
    });

    it('quitar uno que ya no está (404) es éxito idempotente y revalida (#2677)', async () => {
        // Quitado antes en otra pestaña: el objetivo ya se cumple; un error con
        // «Reintentar» dejaba la fila vieja y un reintento que siempre falla.
        m.researchRequest.mockRejectedValueOnce(new AppError('Ese ticker no está en tu watchlist', 'NOT_FOUND', 404));
        const result = await removeFromWatchlist('GONE');
        expect(result).toEqual({ success: true });
        expect(m.revalidatePath).toHaveBeenCalledWith('/watchlist');
    });
});

describe('getWatchlistMonitor', () => {
    it('tope propio sin reintento: las celdas por streaming no cargan ~24 s', async () => {
        // Sin tope caía en el global (15 s) + reintento tras timeout (1+8 s).
        expect(WATCHLIST_MONITOR_TIMEOUT_MS).toBeLessThan(15_000);
        m.researchRequest.mockResolvedValueOnce({ items: { AAPL: { fair_value: 200 } }, earnings_status: 'ok' });
        const out = await getWatchlistMonitor(['aapl', ' MSFT ']);
        expect(m.researchRequest).toHaveBeenCalledWith('/api/watchlist/monitor?tickers=AAPL%2CMSFT', {
            timeoutMs: WATCHLIST_MONITOR_ATTEMPT_TIMEOUT_MS,
            retryOnTimeout: false,
        });
        // Intento + reintento partido caben en el presupuesto total del slot.
        expect(WATCHLIST_MONITOR_ATTEMPT_TIMEOUT_MS * 2).toBeLessThanOrEqual(WATCHLIST_MONITOR_TIMEOUT_MS);
        expect(out).toEqual({
            items: { AAPL: { fair_value: 200 } }, earningsStatus: 'ok',
            unavailable: true, stale: false, staleAsOf: null, missing: ['MSFT'],
        });
    });

    it('un monitor que agota su tope resuelve «unavailable» (N/D), no cuelga el stream', async () => {
        m.researchRequest.mockRejectedValueOnce(new AppError('timeout', 'RESEARCH_API_ERROR', 504));
        await expect(getWatchlistMonitor(['TSLA'])).resolves.toEqual({
            items: {}, earningsStatus: 'unavailable',
            unavailable: true, stale: false, staleAsOf: null, missing: ['TSLA'],
        });
    });

    it('un lote que falla rápido se reintenta partido y rescata las dos mitades', async () => {
        // 12 símbolos en un lote: el intento entero falla rápido (5xx,
        // sin cálculo en curso en el backend) y las mitades de 6 llegan.
        // Antes esto era toda la lista en N/D.
        const symbols = Array.from({ length: 12 }, (_, i) => `SP${String(i).padStart(2, '0')}`);
        m.researchRequest
            .mockRejectedValueOnce(new AppError('timeout', 'RESEARCH_API_ERROR', 504))
            .mockImplementation(async (url: string) => {
                const tickers = decodeURIComponent(url.split('tickers=')[1]).split(',');
                return { items: Object.fromEntries(tickers.map((t) => [t, { fair_value: 10 }])), earnings_status: 'stored' };
            });
        const out = await getWatchlistMonitor(symbols);
        expect(m.researchRequest).toHaveBeenCalledTimes(3);
        expect(Object.keys(out.items)).toHaveLength(12);
        expect(out.unavailable).toBe(false);
        expect(out.missing).toEqual([]);
    });

    it('si una mitad también falla, la otra llega: degradación parcial, no tabla entera', async () => {
        const symbols = Array.from({ length: 12 }, (_, i) => `PT${String(i).padStart(2, '0')}`);
        m.researchRequest
            .mockRejectedValueOnce(new AppError('timeout', 'RESEARCH_API_ERROR', 504))
            .mockImplementation(async (url: string) => {
                const tickers = decodeURIComponent(url.split('tickers=')[1]).split(',');
                if (tickers[0] === 'PT00') throw new AppError('timeout', 'RESEARCH_API_ERROR', 504);
                return { items: Object.fromEntries(tickers.map((t) => [t, { fair_value: 10 }])), earnings_status: 'stored' };
            });
        const out = await getWatchlistMonitor(symbols);
        expect(Object.keys(out.items)).toHaveLength(6);
        expect(out.unavailable).toBe(true);
        expect(out.earningsStatus).toBe('partial');
        expect(out.missing).toEqual(symbols.slice(0, 6));
    });

    it('47 símbolos salen en lotes de 12 ordenados, no en una petición todo-o-nada', async () => {
        const symbols = Array.from({ length: 47 }, (_, i) => `WL${String(46 - i).padStart(2, '0')}`);
        m.researchRequest.mockImplementation(async (url: string) => {
            const tickers = decodeURIComponent(url.split('tickers=')[1]).split(',');
            expect(tickers.length).toBeLessThanOrEqual(12);
            expect(tickers).toEqual([...tickers].sort());
            return { items: Object.fromEntries(tickers.map((t) => [t, { fair_value: 10 }])), earnings_status: 'stored' };
        });
        const out = await getWatchlistMonitor(symbols);
        expect(m.researchRequest).toHaveBeenCalledTimes(4);
        expect(Object.keys(out.items)).toHaveLength(47);
        expect(out.missing).toEqual([]);
    });

    it('56 símbolos: todo lote tiene su primer intento antes que ningún reintento partido', async () => {
        // Re-test 20-dic-2026: 56 empresas salían «Valoración no disponible»
        // en la primera carga y al recargar aparecían. Con el reintento
        // partido dentro del worker, la segunda oleada de lotes ni empezaba
        // antes del corte fijo del slot (7,5 s). Ahora la fase A da su
        // primer intento a los 5 lotes y la fase B parte los fallidos rápido:
        // ninguna mitad (6) se pide antes que el último lote entero (12).
        const symbols = Array.from({ length: 56 }, (_, i) => `FV${String(i).padStart(2, '0')}`);
        const sizes: number[] = [];
        m.researchRequest.mockImplementation(async (url: string) => {
            const tickers = decodeURIComponent(url.split('tickers=')[1]).split(',');
            sizes.push(tickers.length);
            if (tickers.length > 6) throw new AppError('timeout', 'RESEARCH_API_ERROR', 504);
            return { items: Object.fromEntries(tickers.map((t) => [t, { fair_value: 10 }])), earnings_status: 'stored' };
        });
        const out = await getWatchlistMonitor(symbols);
        expect(sizes).toEqual([12, 12, 12, 12, 8, 6, 6, 6, 6, 6, 6, 6, 6, 4, 4]);
        expect(Object.keys(out.items)).toHaveLength(56);
        expect(out.unavailable).toBe(false);
        expect(out.missing).toEqual([]);
    });

    it('sin símbolos no llama al backend', async () => {
        await expect(getWatchlistMonitor([' ', ''])).resolves.toEqual({
            items: {}, earningsStatus: 'skipped',
            unavailable: false, stale: false, staleAsOf: null, missing: [],
        });
        expect(m.researchRequest).not.toHaveBeenCalled();
    });

    it('un lote que agota su presupuesto se relee entero (misma clave de caché), no partido', async () => {
        // Re-test 20-dic-2026: 50 de 56 sin respuesta. Tras un timeout el
        // backend sigue calculando el lote y lo deja en caché por su
        // clave; partirlo creaba claves nuevas que recalculaban en
        // paralelo con el cálculo original y amplificaban la saturación.
        vi.useFakeTimers();
        try {
            const symbols = Array.from({ length: 12 }, (_, i) => `ZZ${String(i).padStart(2, '0')}`);
            const urls: string[] = [];
            m.researchRequest
                .mockImplementationOnce((url: string) => {
                    urls.push(url);
                    return new Promise((_, reject) => setTimeout(
                        () => reject(new AppError('timeout', 'RESEARCH_API_ERROR', 504)),
                        WATCHLIST_MONITOR_ATTEMPT_TIMEOUT_MS,
                    ));
                })
                .mockImplementation(async (url: string) => {
                    urls.push(url);
                    const tickers = decodeURIComponent(url.split('tickers=')[1]).split(',');
                    return { items: Object.fromEntries(tickers.map((t) => [t, { fair_value: 10 }])), earnings_status: 'stored' };
                });
            const pending = getWatchlistMonitor(symbols);
            await vi.advanceTimersByTimeAsync(WATCHLIST_MONITOR_ATTEMPT_TIMEOUT_MS);
            const out = await pending;
            expect(urls).toHaveLength(2);
            expect(urls[1]).toBe(urls[0]);
            expect(Object.keys(out.items)).toHaveLength(12);
            expect(out.unavailable).toBe(false);
            expect(out.missing).toEqual([]);
        } finally {
            vi.useRealTimers();
        }
    });

    it('al vencer el deadline devuelve el parcial ya llegado, no descarta los lotes buenos', async () => {
        vi.useFakeTimers();
        try {
            const symbols = Array.from({ length: 24 }, (_, i) => `ZP${String(i).padStart(2, '0')}`);
            m.researchRequest.mockImplementation((url: string) => {
                const tickers = decodeURIComponent(url.split('tickers=')[1]).split(',');
                if (tickers[0] === 'ZP00') {
                    return Promise.resolve({
                        items: Object.fromEntries(tickers.map((t) => [t, { fair_value: 10 }])),
                        earnings_status: 'stored',
                    });
                }
                return new Promise(() => {}); // lote colgado: ni el tope del cliente lo resuelve
            });
            const pending = getWatchlistMonitor(symbols);
            await vi.advanceTimersByTimeAsync(WATCHLIST_MONITOR_TIMEOUT_MS);
            const out = await pending;
            expect(Object.keys(out.items)).toHaveLength(12);
            expect(out.missing).toEqual(symbols.slice(12));
            expect(out.unavailable).toBe(true);
            expect(out.earningsStatus).toBe('partial');
        } finally {
            vi.useRealTimers();
        }
    });
});

describe('capitalización/PER del backend (presupuesto y concurrencia)', () => {
    it('la petición declara un solo intento acotado, sin caer en el global con reintento', async () => {
        // Antes: sin timeoutMs propio caía en 15 s + reintento (1+8 s) por
        // fila abandonada, compitiendo con el monitor. Ahora un intento
        // de WATCHLIST_METRICS_TIMEOUT_MS que calienta la caché y no se
        // duplica; la fila sigue abandonando a su presupuesto corto.
        m.getResearchCompanyBasics.mockResolvedValue(null);
        m.researchRequest.mockResolvedValue({ market_cap: 1, per: 2, currency: 'USD', sources: [] });
        await getWatchlistEntryData('ZZM1');
        expect(m.researchRequest).toHaveBeenCalledWith('/api/watchlist/metrics/ZZM1', {
            timeoutMs: WATCHLIST_METRICS_TIMEOUT_MS,
            retryOnTimeout: false,
        });
        expect(WATCHLIST_METRICS_TIMEOUT_MS).toBeLessThan(15_000);
    });

    it('la ráfaga por fila no supera el tope de lecturas en vuelo', async () => {
        m.getResearchCompanyBasics.mockResolvedValue(null);
        const resolvers: Array<() => void> = [];
        m.researchRequest.mockImplementation(() => new Promise((resolve) => {
            resolvers.push(() => resolve({ market_cap: 1, per: 2, currency: 'USD', sources: [] }));
        }));
        const symbols = Array.from({ length: 8 }, (_, i) => `ZZC${i}`);
        const pending = symbols.map((symbol) => getWatchlistEntryData(symbol));
        // Solo el tope entra al backend; el resto espera en el front.
        expect(m.researchRequest).toHaveBeenCalledTimes(WATCHLIST_METRICS_CONCURRENCY);
        while (resolvers.length > 0) {
            resolvers.splice(0).forEach((resolve) => resolve());
            await new Promise((resolve) => setTimeout(resolve, 0));
        }
        await Promise.all(pending);
        expect(m.researchRequest).toHaveBeenCalledTimes(8);
    });
});
