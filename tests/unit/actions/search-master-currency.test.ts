/**
 * La divisa que devuelve el master alimenta presetTransactionCurrency: un
 * ticker canónico sin sufijo («ITX», no «ITX.MC») caería en USD por defecto
 * si el buscador pierde la divisa del registro. searchMasterCompanies debe
 * propagarla (en mayúsculas) y dejar ausencia cuando el master no la tiene,
 * nunca inventarla.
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
    process.env.FINNHUB_API_KEY = 'key';
    process.env.FMP_BACKEND_URL = 'https://backend.test';
    return import('@/lib/actions/finnhub.actions');
};

beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(console, 'error').mockImplementation(() => {});
    vi.spyOn(console, 'log').mockImplementation(() => {});
    requireAuthenticatedUser.mockResolvedValue({ id: 'tenant-one' });
    researchIdentityHeaders.mockResolvedValue({});
});

afterEach(() => {
    vi.unstubAllGlobals();
    delete process.env.FINNHUB_API_KEY;
    delete process.env.FMP_BACKEND_URL;
});

describe('searchMasterCompanies: divisa del master', () => {
    it('ITX del master llega con divisa EUR (normalizada a mayúsculas)', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
            ok: true,
            json: async () => ({ results: [{ ticker: 'itx', name: 'Industria de Diseño Textil', exchange: 'BOLSA DE MADRID', currency: 'eur' }] }),
        }));
        fetchJSON.mockRejectedValue(new Error('provider quota exhausted'));
        const { searchStocksWithStatus } = await loadModule();
        const res = await searchStocksWithStatus('itx');
        const itx = res.stocks.find((s) => s.symbol === 'ITX');
        expect(itx).toBeDefined();
        expect(itx?.currency).toBe('EUR');
    });

    it('sin divisa en el master queda ausente, nunca inventada', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
            ok: true,
            json: async () => ({ results: [{ ticker: 'ITX', name: 'Industria de Diseño Textil', exchange: 'BOLSA DE MADRID' }] }),
        }));
        fetchJSON.mockRejectedValue(new Error('provider quota exhausted'));
        const { searchStocksWithStatus } = await loadModule();
        const res = await searchStocksWithStatus('itx');
        const itx = res.stocks.find((s) => s.symbol === 'ITX');
        expect(itx).toBeDefined();
        expect(itx?.currency).toBeUndefined();
    });
});
