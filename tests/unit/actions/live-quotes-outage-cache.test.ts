import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { requestCache } from '@/lib/cache/requestCache';
import { getLiveMarketGroup } from '@/lib/actions/live-quotes.actions';

vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: vi.fn(async () => ({ id: 'fixture' })) }));
vi.mock('@/lib/market/live-quotes', async (importOriginal) => ({
    ...await importOriginal<typeof import('@/lib/market/live-quotes')>(),
    LIVE_QUOTE_GROUPS: [{ key: 'indice', specs: [{ symbol: 'LOCAL', nameKey: 'gspc', kind: 'indice', unit: 'index', decimals: 2 }] }],
    yahooChartRequest: () => ({ url: 'https://fixture.invalid/quote', init: {} }),
}));

beforeEach(() => requestCache.clear());
afterEach(() => { requestCache.clear(); vi.unstubAllGlobals(); vi.useRealTimers(); });

it('el panel espera el precio nuevo a los 30 s y comparte la petición con el render de servidor', async () => {
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(1_800_000_000_000);
    const response = (price: number) => ({
        ok: true, json: async () => ({ chart: { result: [{ meta: {
            regularMarketPrice: price, regularMarketTime: Date.now() / 1000,
        } }] } }),
    });
    const fetcher = vi.fn().mockResolvedValueOnce(response(100));
    vi.stubGlobal('fetch', fetcher);
    const first = await getLiveMarketGroup('indice');
    vi.setSystemTime(Date.now() + 30_000);
    fetcher.mockResolvedValue(response(102));
    const [page, panel, other] = await Promise.all([
        getLiveMarketGroup('indice'), getLiveMarketGroup('indice', true), getLiveMarketGroup('indice', true),
    ]);
    expect(page).toEqual(first);
    expect(panel.groups[0].quotes[0]?.price).toBe(102);
    expect(other).toEqual(panel);
    expect(fetcher).toHaveBeenCalledTimes(2);
});

it('does not cache a total outage as success: an immediate recovery reads the provider again', async () => {
    const fetcher = vi.fn()
        .mockResolvedValueOnce({ ok: false })
        .mockResolvedValue({ ok: true, json: async () => ({ chart: { result: [{ meta: { regularMarketPrice: 123, regularMarketTime: 1_800_000_000 } }] } }) });
    vi.stubGlobal('fetch', fetcher);
    await expect(getLiveMarketGroup('indice')).rejects.toThrow('live_quotes_unavailable');
    const recovered = await getLiveMarketGroup('indice');
    expect(recovered.groups[0].quotes[0]?.price).toBe(123);
    expect(fetcher).toHaveBeenCalledTimes(2);
    expect(await getLiveMarketGroup('indice')).toEqual(recovered);
    expect(fetcher).toHaveBeenCalledTimes(2);
});
