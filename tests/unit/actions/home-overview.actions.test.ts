import { beforeEach, describe, expect, it, vi } from 'vitest';

const { getWatchlistEntryData, getWatchlistState, fetchDatedChanges, getFairValueReading, getScreenerStocksReal, getResearchCompaniesBasics, getResearchCompanyBasics } = vi.hoisted(() => ({
    getWatchlistEntryData: vi.fn<(symbol: string, basics?: unknown) => Promise<unknown>>(),
    getWatchlistState: vi.fn<() => Promise<unknown>>(),
    fetchDatedChanges: vi.fn<(...args: unknown[]) => Promise<unknown>>(async () => ({})),
    getFairValueReading: vi.fn<(symbol: string) => Promise<unknown>>(),
    getScreenerStocksReal: vi.fn<(...args: unknown[]) => Promise<unknown>>(async () => []),
    getResearchCompaniesBasics: vi.fn<(symbols: string[]) => Promise<unknown>>(async () => null),
    getResearchCompanyBasics: vi.fn<(symbol: string) => Promise<unknown>>(async () => null),
}));
vi.mock('@/lib/actions/watchlist.actions', () => ({ getWatchlistEntryData, getWatchlistState }));
vi.mock('@/lib/actions/market-workspace.actions', () => ({ getResearchCompaniesBasics, getResearchCompanyBasics }));
vi.mock('@/lib/market/dated-change', () => ({ fetchDatedChanges }));
// El sondeo cae al precio por símbolo sin usar la red ni una sesión real.
vi.mock('@/lib/research/client', () => ({ researchRequest: async () => ({ quotes: {} }) }));
vi.mock('@/lib/actions/screener.actions', () => ({ getFairValueReading, getScreenerStocksReal }));

import { getHomeWatchlistPreview, getHomeOpportunities } from '@/lib/actions/home-overview.actions';
import { DCF_MIN_UPSIDE_PCT } from '@/lib/overview/dcf-candidates';

beforeEach(() => {
    vi.resetAllMocks();
    fetchDatedChanges.mockResolvedValue({});
    getScreenerStocksReal.mockResolvedValue([]);
    // Por defecto el agregado no existe: oleada por símbolo (despliegue
    // escalonado front/back), que además no encuentra la empresa.
    getResearchCompaniesBasics.mockResolvedValue(null);
    getResearchCompanyBasics.mockResolvedValue(null);
});

describe('getHomeWatchlistPreview: Server-Timing por sub-lectura', () => {
    it('anota state, basics, dated y quote-N sin cambiar el resultado', async () => {
        getWatchlistState.mockResolvedValue({ items: [{ symbol: 'AAPL' }, { symbol: 'MSFT' }], unavailable: false });
        getWatchlistEntryData.mockImplementation(async (sym: string) => (
            { symbol: sym, name: sym, price: 1, currency: 'USD', changePercent: 0, priceKind: 'live', priceAsOf: null }));
        const names: string[] = [];
        const timer = {
            measure: async <T,>(name: string, fn: () => Promise<T>) => { names.push(name); return fn(); },
            lap: () => undefined,
            header: () => '',
        };
        const withTimer = await getHomeWatchlistPreview(5, timer);
        expect(names.sort()).toEqual(['basics', 'dated', 'quote-0', 'quote-1', 'state']);
        const without = await getHomeWatchlistPreview(5);
        expect(withTimer).toEqual(without);
    });

    it('un timer mal formado se ignora (llamada directa), el resultado es el mismo', async () => {
        getWatchlistState.mockResolvedValue({ items: [], unavailable: false });
        const out = await getHomeWatchlistPreview(5, {} as never);
        expect(out).toEqual({ unavailable: false, total: 0, items: [] });
    });
});

describe('getHomeWatchlistPreview', () => {
    it('watchlist no disponible -> se declara, sin items', async () => {
        getWatchlistState.mockResolvedValue({ items: [], unavailable: true });
        expect(await getHomeWatchlistPreview(5)).toEqual({ unavailable: true, total: 0, items: [] });
    });

    it('conserva la cotización viva y el cierre de sesión más reciente, aunque la BD se haya actualizado después', async () => {
        getWatchlistState.mockResolvedValue({ items: [{ symbol: 'AAPL' }, { symbol: 'MSFT' }], unavailable: false });
        const close = { symbol: 'MSFT', name: 'Microsoft', price: 428.19, currency: 'USD', changePercent: -2.66,
            priceKind: 'close', priceAsOf: '2026-12-14', priceSource: 'Yahoo Finance', priceTimestamp: null };
        getWatchlistEntryData.mockImplementation(async (sym: string) => sym === 'AAPL'
            ? { symbol: 'AAPL', name: 'Apple', price: 150, currency: 'USD', changePercent: 1.2, priceKind: 'live', priceAsOf: null }
            : close);
        fetchDatedChanges.mockResolvedValue({
            AAPL: { price: 149, currency: 'USD', date: '2026-12-14' },
            MSFT: { price: 480, changePercent: 1.05, currency: 'USD', date: '2026-11-20', registeredAt: '2026-12-15T00:55:00Z' },
        });
        const preview = await getHomeWatchlistPreview(5);
        expect(preview.total).toBe(2);
        expect(preview.items[0]).toMatchObject({ symbol: 'AAPL', price: 150, priceKind: 'live' });
        expect(preview.items[1]).toMatchObject({ ...close, priceRegisteredAt: null });
    });

    it('a igualdad de sesión conserva el oficial completo, sin tomar el cambio de otro cierre tras un split', async () => {
        getWatchlistState.mockResolvedValue({ items: [{ symbol: 'CGEO.L' }], unavailable: false });
        getWatchlistEntryData.mockResolvedValue({ symbol: 'CGEO.L', price: 3.25, currency: 'GBP', changePercent: -50,
            priceKind: 'close', priceAsOf: '2026-10-19', priceSource: 'Yahoo Finance' });
        fetchDatedChanges.mockResolvedValue({ 'CGEO.L': { price: 3.18, changePercent: null, currency: 'GBP',
            date: '2026-10-19', source: 'yfinance', registeredAt: '2026-10-19T20:00:00Z' } });
        const { items } = await getHomeWatchlistPreview(5);
        expect(items[0]).toMatchObject({ price: 3.18, currency: 'GBP', changePercent: null, priceAsOf: '2026-10-19',
            priceKind: 'close', priceSource: 'yfinance', priceTimestamp: null, priceRegisteredAt: '2026-10-19T20:00:00Z' });
    });

    it('un símbolo que falla queda en N/D; nunca se fabrica un 0', async () => {
        getWatchlistState.mockResolvedValue({ items: [{ symbol: 'ROTO' }], unavailable: false });
        getWatchlistEntryData.mockRejectedValue(new Error('proveedor caído'));
        const preview = await getHomeWatchlistPreview(5);
        expect(preview.items[0]).toEqual({ symbol: 'ROTO', name: 'ROTO', nameUnavailable: false, price: null, currency: null, changePercent: null, priceKind: null, priceAsOf: null, priceSource: null, priceTimestamp: null, priceRegisteredAt: null, noQuoteReason: 'error' });
    });

    it.each([[false, 'missing'], [true, 'quoteTimedOut']] as const)('distingue ausencia de precio de corte del proveedor (%s)', async (quoteTimedOut, noQuoteReason) => {
        getWatchlistState.mockResolvedValue({ items: [{ symbol: 'AAPL' }], unavailable: false });
        getWatchlistEntryData.mockResolvedValue({ symbol: 'AAPL', price: null, quoteTimedOut });
        const preview = await getHomeWatchlistPreview(5);
        expect(preview.items[0]).toMatchObject({ price: null, noQuoteReason });
    });

    it('respeta el límite de la página pero total cuenta la lista entera', async () => {
        getWatchlistState.mockResolvedValue({ items: [{ symbol: 'A' }, { symbol: 'B' }, { symbol: 'C' }], unavailable: false });
        getWatchlistEntryData.mockImplementation(async (symbol: string) => ({ symbol, name: symbol, price: 1, currency: 'USD', changePercent: 0, priceKind: 'live', priceAsOf: null }));
        const preview = await getHomeWatchlistPreview(2);
        expect(preview.total).toBe(3);
        expect(preview.items).toHaveLength(2);
    });

    it('masters en UNA llamada agregada y entradas resueltas con esos basics', async () => {
        getWatchlistState.mockResolvedValue({ items: [{ symbol: 'AAPL' }, { symbol: 'AENA' }], unavailable: false });
        getResearchCompaniesBasics.mockResolvedValue({
            AAPL: { ticker: 'AAPL', name: 'Apple Inc', exchange: 'NASDAQ', currency: 'USD' },
            AENA: { ticker: 'AENA', name: 'Aena S.M.E. SA', exchange: 'BME', currency: 'EUR' },
        });
        getWatchlistEntryData.mockImplementation(async (symbol: string) => ({ symbol, name: symbol, price: 1, currency: 'USD', changePercent: 0, priceKind: 'live', priceAsOf: null }));
        const preview = await getHomeWatchlistPreview(5);
        expect(getResearchCompaniesBasics).toHaveBeenCalledTimes(1);
        expect(getResearchCompaniesBasics).toHaveBeenCalledWith(['AAPL', 'AENA']);
        expect(getResearchCompanyBasics).not.toHaveBeenCalled();
        // La entrada recibe el master pre-resuelto (no vuelve a pedirlo).
        expect(getWatchlistEntryData).toHaveBeenCalledWith('AAPL', expect.objectContaining({ name: 'Apple Inc' }));
        expect(preview.items).toHaveLength(2);
    });

    it('sin agregado en el backend: oleada por símbolo como antes', async () => {
        getWatchlistState.mockResolvedValue({ items: [{ symbol: 'AAPL' }], unavailable: false });
        getResearchCompaniesBasics.mockResolvedValue(null);
        getResearchCompanyBasics.mockResolvedValue({ ticker: 'AAPL', name: 'Apple Inc', currency: 'USD' });
        getWatchlistEntryData.mockResolvedValue({ symbol: 'AAPL', name: 'Apple Inc', price: 150, currency: 'USD', changePercent: 1, priceKind: 'live', priceAsOf: null });
        await getHomeWatchlistPreview(5);
        expect(getResearchCompanyBasics).toHaveBeenCalledWith('AAPL');
        expect(getWatchlistEntryData).toHaveBeenCalledWith('AAPL', expect.objectContaining({ name: 'Apple Inc' }));
    });

    it('cotización colgada: a los 3 s la tarjeta usa el cierre datado con nombre del master', async () => {
        vi.useFakeTimers();
        try {
            getWatchlistState.mockResolvedValue({ items: [{ symbol: 'CGEO.L' }], unavailable: false });
            getResearchCompaniesBasics.mockResolvedValue({ 'CGEO.L': { ticker: 'CGEO.L', name: 'CGeo', currency: 'GBP' } });
            getWatchlistEntryData.mockReturnValue(new Promise(() => {}));
            fetchDatedChanges.mockResolvedValue({ 'CGEO.L': { price: 3.18, changePercent: -0.82, currency: 'GBp', date: '2026-10-16', source: 'yfinance', registeredAt: null } });
            const promise = getHomeWatchlistPreview(5);
            await vi.advanceTimersByTimeAsync(3000);
            const preview = await promise;
            expect(preview.items[0]).toEqual({
                symbol: 'CGEO.L', name: 'CGeo', nameUnavailable: false, price: 3.18, currency: 'GBp', changePercent: -0.82, priceKind: 'close', priceAsOf: '2026-10-16', noQuoteReason: null,
                priceSource: 'yfinance', priceTimestamp: null, priceRegisteredAt: null,
            });
        } finally {
            vi.useRealTimers();
        }
    });

    it('cotización colgada y sin cierre datado: N/D honesto con nombre y divisa del master, nunca un 0', async () => {
        vi.useFakeTimers();
        try {
            getWatchlistState.mockResolvedValue({ items: [{ symbol: 'AENA' }], unavailable: false });
            getResearchCompaniesBasics.mockResolvedValue({ AENA: { ticker: 'AENA', name: 'Aena S.M.E. SA', currency: 'EUR' } });
            getWatchlistEntryData.mockReturnValue(new Promise(() => {}));
            const promise = getHomeWatchlistPreview(5);
            await vi.advanceTimersByTimeAsync(3000);
            const preview = await promise;
            expect(preview.items[0]).toEqual({
                symbol: 'AENA', name: 'Aena S.M.E. SA', nameUnavailable: false, price: null, currency: 'EUR', changePercent: null, priceKind: null, priceAsOf: null, priceSource: null, priceTimestamp: null, priceRegisteredAt: null, noQuoteReason: 'timedOut',
            });
        } finally {
            vi.useRealTimers();
        }
    });
});


describe('getHomeOpportunities', () => {
    const row = (symbol: string, has = true) => ({ symbol, has_fundamentals: has });

    it('no propone una tesis caducada aunque aún figure como publicada y con un +80 %', async () => {
        getScreenerStocksReal.mockResolvedValue([row('OLD'), row('NEW')]);
        getWatchlistEntryData.mockResolvedValue({ price: 100, currency: 'USD' });
        getFairValueReading.mockImplementation(async (sym) => ({
            value: 180, publishable: true, source: 'tesis', label: 'Tesis', asOf: '2026-09-10',
            stale: sym === 'OLD', currency: 'USD',
        }));
        const [old, current] = await getHomeOpportunities({ marketCapMoreThan: 0, limit: 50, candidateLimit: 2 });
        expect(old).toEqual({ evaluated: true, opportunity: null });
        expect(current.opportunity).toMatchObject({ symbol: 'NEW', upside: 80, stale: false });
    });

    it('candidatas con fundamentales primero, acotadas a candidateLimit', async () => {
        getScreenerStocksReal.mockResolvedValue([row('SIN1', false), row('CON1'), row('CON2'), row('SIN2', false)]);
        getWatchlistEntryData.mockImplementation(async (symbol: string) => ({ symbol, name: symbol, price: 100, currency: 'USD' }));
        getFairValueReading.mockResolvedValue({ value: 200, publishable: true, label: 'Motor', asOf: '2026-10-27', currency: 'USD' });
        const result = await getHomeOpportunities({ marketCapMoreThan: 1e9, limit: 50, candidateLimit: 3 });
        expect(result.map((r) => (r.opportunity?.symbol ?? ''))).toEqual(['CON1', 'CON2', 'SIN1']);
    });

    it('upside por encima del mínimo -> oportunidad; por debajo -> evaluada sin oportunidad', async () => {
        getScreenerStocksReal.mockResolvedValue([row('BARATA'), row('CARA')]);
        getWatchlistEntryData.mockImplementation(async (symbol: string) => ({ symbol, name: symbol, price: 100, currency: 'USD' }));
        getFairValueReading.mockImplementation(async (sym: string) =>
            sym === 'BARATA' ? { value: 150, publishable: true, label: 'Tesis', asOf: null, currency: 'USD' } : { value: 100 + DCF_MIN_UPSIDE_PCT, publishable: true, label: 'Tesis', asOf: null, currency: 'USD' });
        const [barata, cara] = await getHomeOpportunities({ marketCapMoreThan: 0, limit: 50, candidateLimit: 10 });
        expect(barata).toMatchObject({ evaluated: true });
        expect(barata.opportunity).toMatchObject({ symbol: 'BARATA', fairValue: 150, orientation: false });
        expect(cara).toEqual({ evaluated: true, opportunity: null }); // upside = umbral exacto no supera
    });

    it('DCF no publicable -> evaluada sin oportunidad: el potencial orientativo no se muestra ni rankea', async () => {
        getScreenerStocksReal.mockResolvedValue([row('X')]);
        getWatchlistEntryData.mockResolvedValue({ symbol: 'X', name: 'X', price: 100, currency: 'EUR' });
        getFairValueReading.mockResolvedValue({ value: 200, publishable: false, label: 'Motor de valoración', asOf: '2026-10-27', currency: 'EUR' });
        const [x] = await getHomeOpportunities({ marketCapMoreThan: 0, limit: 50, candidateLimit: 10 });
        expect(x).toEqual({ evaluated: true, opportunity: null });
    });

    it('sin lectura o sin precio -> no evaluada; un fallo no tira el lote', async () => {
        getScreenerStocksReal.mockResolvedValue([row('A'), row('B'), row('C')]);
        getFairValueReading.mockImplementation(async (sym: string) => { if (sym === 'C') throw new Error('caído'); return null; });
        getWatchlistEntryData.mockImplementation(async (symbol: string) => ({ symbol, name: symbol, price: symbol === 'B' ? 0 : 100, currency: 'USD' }));
        const result = await getHomeOpportunities({ marketCapMoreThan: 0, limit: 50, candidateLimit: 10 });
        expect(result).toEqual([
            { evaluated: false, opportunity: null },
            { evaluated: false, opportunity: null },
            { evaluated: false, opportunity: null },
        ]);
    });
});
