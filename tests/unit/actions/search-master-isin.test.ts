/**
 * Busqueda por ISIN y clase de accion con barra (equipo 3, 2026-12-12):
 * el master ya busca por ISIN; el frontend debe mostrarlo, no mezclar el
 * difuso del proveedor tras un ISIN exacto, y «BRK/B» debe llegar como
 * «BRK.B» a las fuentes.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const { requireAuthenticatedUser, fetchJSON, researchIdentityHeaders } = vi.hoisted(() => ({
    requireAuthenticatedUser: vi.fn(),
    fetchJSON: vi.fn(),
    researchIdentityHeaders: vi.fn(),
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser }));
vi.mock('@/lib/upstream/finnhub', () => ({ fetchJSON }));
vi.mock('@/lib/auth/research-identity', () => ({ researchIdentityHeaders }));
vi.mock('@/lib/cache/memoryTTL', () => ({ cachedFetch: (_k: string, fetcher: () => Promise<unknown>) => fetcher() }));
vi.mock('@/lib/actions/newsSources.actions', () => ({ getNewsWithFallback: vi.fn() }));

const loadModule = async () => {
    vi.resetModules();
    process.env.FINNHUB_API_KEY = 'test-key';
    process.env.FMP_BACKEND_URL = 'https://backend.test';
    return import('@/lib/actions/finnhub.actions');
};

beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(console, 'error').mockImplementation(() => {});
    requireAuthenticatedUser.mockResolvedValue({ id: 'tenant-one' });
    researchIdentityHeaders.mockResolvedValue({});
});

afterEach(() => {
    vi.unstubAllGlobals();
    delete process.env.FINNHUB_API_KEY;
    delete process.env.FMP_BACKEND_URL;
});

describe('searchStocksWithStatus: ISIN y BRK/B', () => {
    it('ISIN exacto: solo el acierto del master, con su ISIN, sin difuso', async () => {
        const fetchMock = vi.fn().mockResolvedValue({
            ok: true,
            json: async () => ({
                results: [{
                    ticker: 'SAN', name: 'BANCO SANTANDER, S.A.', exchange: 'BME',
                    currency: 'EUR', isin: 'ES0113900J37',
                }],
            }),
        });
        vi.stubGlobal('fetch', fetchMock);
        fetchJSON.mockResolvedValue({
            result: [{ symbol: 'XYZ', displaySymbol: 'XYZ', description: 'Ruido', type: 'Common Stock' }],
        });
        const { searchStocksWithStatus } = await loadModule();

        const res = await searchStocksWithStatus('ES01 1390 0J37');

        expect(res.status).toBe('ok');
        expect(res.stocks.map((s) => s.symbol)).toEqual(['SAN']);
        expect(res.stocks[0].isin).toBe('ES0113900J37');
        expect(fetchJSON).not.toHaveBeenCalled();
    });

    it('BRK/B se normaliza a BRK.B antes de consultar el master', async () => {
        const fetchMock = vi.fn().mockResolvedValue({
            ok: true,
            json: async () => ({
                results: [{
                    ticker: 'BRK.B', name: 'Berkshire Hathaway Inc', exchange: 'NYSE',
                    currency: 'USD', isin: null,
                }],
            }),
        });
        vi.stubGlobal('fetch', fetchMock);
        fetchJSON.mockResolvedValue({ result: [] });
        const { searchStocksWithStatus } = await loadModule();

        const res = await searchStocksWithStatus('BRK/B');

        expect(String(fetchMock.mock.calls[0][0])).toContain('q=BRK.B');
        expect(res.stocks[0].symbol).toBe('BRK.B');
        expect(res.stocks[0].isin).toBeUndefined();
    });
});
