// @vitest-environment node
import { beforeEach, describe, expect, it, vi } from 'vitest';

const {
    requireAuthenticatedUser, connectToDatabase,
    accountFindOne, accountCreate, accountFindOneAndUpdate,
    tradeFind, tradeFindOne, tradeCreate,
    computeManualDemoAccount, docsToLedger, cacheGetChain,
} = vi.hoisted(() => ({
    requireAuthenticatedUser: vi.fn<(...args: any[]) => any>(),
    connectToDatabase: vi.fn<(...args: any[]) => any>(),
    accountFindOne: vi.fn<(...args: any[]) => any>(),
    accountCreate: vi.fn<(...args: any[]) => any>(async () => [{}]),
    accountFindOneAndUpdate: vi.fn<(...args: any[]) => any>(),
    tradeFind: vi.fn<(...args: any[]) => any>(),
    tradeFindOne: vi.fn<(...args: any[]) => any>(),
    tradeCreate: vi.fn<(...args: any[]) => any>(async () => [{}]),
    computeManualDemoAccount: vi.fn<(...args: any[]) => any>(),
    docsToLedger: vi.fn<(...args: any[]) => any>(() => ({ entries: [], violations: [] })),
    cacheGetChain: vi.fn<(...args: any[]) => any>(),
}));

vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser }));
vi.mock('@/database/mongoose', () => ({ connectToDatabase }));
vi.mock('@/database/models/manual-demo.model', () => ({
    MANUAL_DEMO_STARTING_CASH_EUR: 100000,
    ManualDemoAccount: { findOne: accountFindOne, create: accountCreate, findOneAndUpdate: accountFindOneAndUpdate },
    ManualDemoTrade: { find: tradeFind, findOne: tradeFindOne, create: tradeCreate },
}));
vi.mock('@/lib/paper-trading/accounting', () => ({ computeManualDemoAccount }));
vi.mock('@/lib/paper-trading/ledger-adapter', () => ({ docsToLedger }));
// Caché PASSTHROUGH: ejecuta el fetcher real (finnhubOnlyQuote/backendYahooQuote)
// para cubrir los paths de fetch; la envoltura aporta fetchedAt/saturated.
vi.mock('@/lib/market/quote-cache', () => ({
    createQuoteCache: () => ({
        getQuote: async (symbol: string, fetcher: (s: string) => Promise<object>) => ({
            ...(await fetcher(symbol)), fetchedAt: 111, saturated: false,
        }),
    }),
    combineAbortSignals: (s: AbortSignal) => s,
}));
vi.mock('@/lib/market/cboe-options', async (importActual) => ({
    ...(await importActual<typeof import('@/lib/market/cboe-options')>()),
    createCboeChainCache: () => ({ getChain: cacheGetChain }),
}));

const chainOf = (result: unknown) => {
    const q = {
        sort: () => q,
        session: () => q,
        then: (resolve: (v: unknown) => unknown, reject?: (e: unknown) => unknown) => Promise.resolve(result).then(resolve, reject),
    };
    return q;
};

const NOW = 1_795_500_000_000;
const applePosition = { instrumentKey: 'A:AAPL', name: 'Apple', kind: 'accion', currency: 'USD', quantity: 2, avgCost: 100, realizedPnl: 0 };
const stateWith = (cashEUR = 100000, cashUSD = 0, positions: object[] = []) => ({
    cashByCurrency: { EUR: cashEUR, USD: cashUSD },
    realizedPnlByCurrency: { EUR: 0, USD: 0 },
    positions,
    violations: [] as string[],
});
let state = stateWith();

const load = () => import('@/lib/actions/manual-demo.actions');
const listingPayload = [{ symbol: 'AAPL', currency: 'USD' }];

beforeEach(() => {
    vi.resetModules();
    vi.resetAllMocks();
    vi.spyOn(console, 'error').mockImplementation(() => {});
    vi.spyOn(Date, 'now').mockReturnValue(NOW + 60_000);
    state = stateWith(100000, 0, [applePosition]);
    computeManualDemoAccount.mockImplementation(() => state);
    docsToLedger.mockImplementation(() => ({ entries: [], violations: [] }));
    requireAuthenticatedUser.mockResolvedValue({ id: 'user-1' });
    connectToDatabase.mockResolvedValue({ startSession: async () => ({ withTransaction: async (fn: () => Promise<void>) => { await fn(); }, endSession: async () => {} }) });
    tradeFind.mockImplementation(() => chainOf([]));
    tradeFindOne.mockImplementation(() => chainOf(null));
    tradeCreate.mockResolvedValue([{}] as never);
    accountFindOne.mockImplementation(() => chainOf({ userId: 'user-1', version: 1, cashEUR: 100000, cashUSD: 0 }));
    accountCreate.mockResolvedValue([{}] as never);
    accountFindOneAndUpdate.mockResolvedValue({ userId: 'user-1', version: 2 });
    cacheGetChain.mockResolvedValue({ chain: new Map(), fetchFailed: false, retryAfterSeconds: null, fetchedAt: null, saturated: false });
    delete process.env.FINNHUB_API_KEY;
    delete process.env.FMP_BACKEND_URL;
    delete process.env.RESEARCH_AUTH_SECRET;
});

describe('paths de fetch reales de la valoración', () => {
    it('el listado cacheado se reutiliza dentro del TTL: una sola descarga para dos valoraciones', async () => {
        process.env.FINNHUB_API_KEY = 'key';
        const fetchMock = vi.fn<(...args: any[]) => any>(async (url: string) =>
            url.includes('/stock/symbol')
                ? ({ ok: true, json: async () => listingPayload } as Response)
                : ({ ok: true, json: async () => ({ c: 150, t: Math.floor(NOW / 1000) }) } as Response));
        vi.stubGlobal('fetch', fetchMock);
        const m = await load();
        await m.getManualDemoValuation();
        const second = await m.getManualDemoValuation();
        const listingCalls = fetchMock.mock.calls.filter(([url]) => String(url).includes('/stock/symbol')).length;
        expect(listingCalls).toBe(1);
        const valuation = (second as { valuation: { coverage: { valued: number } } }).valuation;
        expect(valuation.coverage.valued).toBe(1);
        vi.unstubAllGlobals();
    });

    it('429 con Retry-After numérico se propaga; no numérico no', async () => {
        process.env.FINNHUB_API_KEY = 'key';
        vi.stubGlobal('fetch', vi.fn<(...args: any[]) => any>(async (url: string) =>
            url.includes('/stock/symbol')
                ? ({ ok: true, json: async () => listingPayload } as Response)
                : ({ ok: false, headers: { get: () => '30' } } as unknown as Response)));
        const m = await load();
        expect(await m.getManualDemoValuation()).toMatchObject({ ok: true, quoteFetchFailed: true, retryAfterSeconds: 30 });
        vi.unstubAllGlobals();

        vi.resetModules();
        process.env.FINNHUB_API_KEY = 'key';
        vi.stubGlobal('fetch', vi.fn<(...args: any[]) => any>(async (url: string) =>
            url.includes('/stock/symbol')
                ? ({ ok: true, json: async () => listingPayload } as Response)
                : ({ ok: false, headers: { get: () => null } } as unknown as Response)));
        const m2 = await load();
        expect(await m2.getManualDemoValuation()).toMatchObject({ ok: true, quoteFetchFailed: true, retryAfterSeconds: null });
        vi.unstubAllGlobals();
    });

    it('red caída en la cotización -> fetchFailed sin Retry-After, filas N/D', async () => {
        process.env.FINNHUB_API_KEY = 'key';
        vi.stubGlobal('fetch', vi.fn<(...args: any[]) => any>(async (url: string) => {
            if (url.includes('/stock/symbol')) return { ok: true, json: async () => listingPayload } as Response;
            throw new Error('network down');
        }));
        const m = await load();
        const result = await m.getManualDemoValuation();
        expect(result).toMatchObject({ ok: true, quoteFetchFailed: true, retryAfterSeconds: null });
        expect((result as { valuation: { coverage: { valued: number } } }).valuation.coverage.valued).toBe(0);
        vi.unstubAllGlobals();
    });

    it('listado no-OK NO se cachea: la siguiente valoración lo reintenta', async () => {
        process.env.FINNHUB_API_KEY = 'key';
        const fetchMock = vi.fn<(...args: any[]) => any>(async (url: string) =>
            url.includes('/stock/symbol')
                ? ({ ok: false, headers: { get: () => null } } as unknown as Response)
                : ({ ok: true, json: async () => ({ c: 150, t: Math.floor(NOW / 1000) }) } as Response));
        vi.stubGlobal('fetch', fetchMock);
        const m = await load();
        const first = await m.getManualDemoValuation();
        expect(first).toMatchObject({ ok: true, listingUnavailable: true });
        const second = await m.getManualDemoValuation();
        expect(second).toMatchObject({ ok: true, listingUnavailable: true });
        const listingCalls = fetchMock.mock.calls.filter(([url]) => String(url).includes('/stock/symbol')).length;
        expect(listingCalls).toBe(2);
        vi.unstubAllGlobals();
    });

    it('dos valoraciones a la vez comparten UNA descarga del listado', async () => {
        process.env.FINNHUB_API_KEY = 'key';
        let resolveListing: ((v: unknown) => void) | null = null;
        const fetchMock = vi.fn<(...args: any[]) => any>((url: string) => {
            if (url.includes('/stock/symbol')) return new Promise((resolve) => { resolveListing = resolve; });
            return Promise.resolve({ ok: true, json: async () => ({ c: 150, t: Math.floor(NOW / 1000) }) } as Response);
        });
        vi.stubGlobal('fetch', fetchMock);
        const m = await load();
        const p1 = m.getManualDemoValuation();
        const p2 = m.getManualDemoValuation();
        for (let i = 0; i < 100 && !resolveListing; i += 1) await new Promise((resolve) => setImmediate(resolve));
        resolveListing!({ ok: true, json: async () => listingPayload });
        const [r1, r2] = await Promise.all([p1, p2]);
        expect(r1).toMatchObject({ ok: true, listingUnavailable: false });
        expect(r2).toMatchObject({ ok: true, listingUnavailable: false });
        const listingCalls = fetchMock.mock.calls.filter(([url]) => String(url).includes('/stock/symbol')).length;
        expect(listingCalls).toBe(1);
        vi.unstubAllGlobals();
    });

    it('cotización OK pasa por el saneado y valora la fila', async () => {
        process.env.FINNHUB_API_KEY = 'key';
        vi.stubGlobal('fetch', vi.fn<(...args: any[]) => any>(async (url: string) =>
            url.includes('/stock/symbol')
                ? ({ ok: true, json: async () => listingPayload } as Response)
                : ({ ok: true, json: async () => ({ c: 150, t: Math.floor(NOW / 1000) }) } as Response)));
        const m = await load();
        const result = await m.getManualDemoValuation();
        expect(result).toMatchObject({ ok: true, quoteFetchFailed: false });
        const valuation = (result as { valuation: { rows: Array<{ status: string; marketValue: number | null }>; coverage: { valued: number } } }).valuation;
        expect(valuation.rows[0]).toMatchObject({ status: 'valorada', marketValue: 300 });
        expect(valuation.coverage.valued).toBe(1);
        vi.unstubAllGlobals();
    });
});
