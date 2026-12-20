import { beforeAll, describe, expect, it, vi } from 'vitest';

// Vista de seguimiento (captura de Nicolás, 2026-12-12): cabecera «Mi lista
// de seguimiento» con nº de instrumentos, accesos Noticias/Detalles/Análisis
// y barra sobre/infravalorados con el valor justo publicable y su
// procedencia. Sin dato publicable no entra en la barra: «sin valoración».
const m = vi.hoisted(() => ({ dated: vi.fn(), dca: vi.fn(), monitor: vi.fn(), basics: vi.fn() }));
vi.mock('@/lib/actions/watchlist-new-13f.actions', () => ({ getWatchlistNew13f: async () => ({ items: [], unavailable: false }) }));
vi.mock('@/lib/market/dated-change', () => ({ fetchDatedChanges: m.dated }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({ id: 'u1' }) }));
vi.mock('@/lib/i18n/server', () => ({
    getT: async () => (key: string, p?: Record<string, unknown>) => (p ? `${key}:${JSON.stringify(p)}` : key),
    getLocale: async () => 'es',
    getFormat: async () => ({
        formatMarketCap: String, formatMarketDate: (d: string) => d, formatNumber: String, formatPercent: String,
        formatPrice: (n: number) => `$${n}`, na: 'N/D',
    }),
}));
vi.mock('@/lib/actions/watchlist.actions', () => ({
    getWatchlistState: async () => ({
        items: [
            { symbol: 'AAPL', addedAt: new Date(0), analysis: null },
            { symbol: 'MSFT', addedAt: new Date(0), analysis: null },
            { symbol: 'SAN', addedAt: new Date(0), analysis: null },
        ],
        unavailable: false,
    }),
    getWatchlistThesisCoverage: async () => ({ coverage: null, unavailable: true }),
    getWatchlistEntryData: async (symbol: string) => ({ symbol, name: symbol, exchange: 'NASDAQ', currency: 'USD', price: 100, change: 1, changePercent: 1, marketCap: 1, peRatio: 10, priceKind: 'live', priceAsOf: null, quoteSymbol: null }),
    getWatchlistMonitor: m.monitor,
}));
vi.mock('@/lib/actions/market-workspace.actions', () => ({
    getResearchCompaniesBasics: m.basics,
    getResearchCompanyBasics: async () => null,
}));
vi.mock('@/lib/actions/finnhub.actions', () => ({ getProfile: async () => null }));
vi.mock('@/lib/actions/portfolio.actions', () => ({ getPortfolioFxContext: async () => ({ fxRates: {}, baseCurrency: 'EUR' }) }));
vi.mock('@/lib/actions/dca-signals.actions', () => ({ getDcaSignals: m.dca }));

type El = { type?: { name?: string } | string; props?: Record<string, unknown> };
function find(node: unknown, match: (el: El) => boolean, out: El[] = []): El[] {
    if (Array.isArray(node)) node.forEach((n) => find(n, match, out));
    else if (node && typeof node === 'object') {
        const el = node as El;
        if (match(el)) out.push(el);
        if (el.props) Object.values(el.props).forEach((v) => find(v, match, out));
    }
    return out;
}

let WatchlistPage: typeof import('@/app/(root)/watchlist/page')['default'];
beforeAll(async () => {
    ({ default: WatchlistPage } = await import('@/app/(root)/watchlist/page'));
});

describe('vista de seguimiento: cabecera, accesos y barra de valoración', () => {
    it('pinta título, nº de instrumentos y chips a superficies existentes', async () => {
        m.basics.mockResolvedValue({});
        m.dated.mockResolvedValue({});
        m.dca.mockResolvedValue({ data: null, unavailable: false });
        m.monitor.mockResolvedValue({ items: {}, earningsStatus: 'ok' });
        const page = await WatchlistPage({ searchParams: Promise.resolve({}) });
        const seen = new WeakSet<object>();
        const json = JSON.stringify(page, (_key, value: unknown) => {
            if (value && typeof value === 'object') {
                if (seen.has(value)) return undefined;
                seen.add(value);
            }
            return typeof value === 'function' ? undefined : value;
        });
        expect(json).toContain('watchlist.page.overview.listTitle');
        expect(json).toContain('watchlist.page.overview.instrumentsMany');
        expect(json).toContain('/research/news?lane=para-ti');
        for (const [id, label] of [['watchlist-detalles', 'details'], ['watchlist-analisis', 'analysis']]) {
            expect(find(page, (el) => el.props?.href === `#${id}`)).toHaveLength(1);
            const targets = find(page, (el) => el.props?.id === id);
            expect(targets).toHaveLength(1);
            expect(targets[0].props).toMatchObject({
                role: 'group', 'aria-label': `watchlist.page.overview.${label}`, tabIndex: -1,
            });
        }
    });

    it('la barra cuenta solo valor justo publicable y declara sin valoración', async () => {
        m.basics.mockResolvedValue({});
        m.dated.mockResolvedValue({});
        m.dca.mockResolvedValue({ data: null, unavailable: false });
        m.monitor.mockResolvedValue({
            items: {
                AAPL: { fair_value: 80, fair_value_publishable: true, fair_value_source: 'tesis', fair_value_label: 'OFICIAL', valuation_side: 'sobrevalorada' },
                MSFT: { fair_value: 140, fair_value_publishable: true, fair_value_source: 'motor', fair_value_label: 'INFERIDO', valuation_side: 'infravalorada' },
                // Orientativo no publicable dentro de banda, con el ratio
                // que el monitor real trae: segmento inferido propio. Sin
                // ratio comparable se retendría (cuarentena), no contaría.
                SAN: { fair_value: 90, fair_value_publishable: false, fair_value_source: 'motor_orientativo', fair_value_label: 'INFERIDO', valuation_side: 'infravalorada', fair_value_ratio: 0.9 },
            },
            earningsStatus: 'ok',
        });
        const page = await WatchlistPage({ searchParams: Promise.resolve({}) });
        const streams = find(page, (el) => typeof el.type === 'function' && el.type.name === 'MonitorStockStream');
        const resolved = await Promise.all(streams.map((el) => (el.type as (props: unknown) => Promise<unknown>)(el.props)));
        const seen = new WeakSet<object>();
        const json = JSON.stringify(resolved, (_key, value: unknown) => {
            if (value && typeof value === 'object') {
                if (seen.has(value)) return undefined;
                seen.add(value);
            }
            return typeof value === 'function' ? undefined : value;
        });
        expect(json).toContain('watchlist-valuation-overview');
        expect(json).toContain('watchlist.page.overview.overvalued:{\\"count\\":1}');
        expect(json).toContain('watchlist.page.overview.undervalued:{\\"count\\":1}');
        expect(json).toContain('watchlist.page.overview.indicative:{\\"count\\":1}');
        expect(json).not.toContain('watchlist.page.overview.unrated');
        // Procedencia de todos los cubiertos (3): tesis 1 + motor 2
        // (publicable + orientativo); suma = cobertura declarada.
        const source = JSON.stringify({
            labels: 'OFICIAL / INFERIDO',
            source: 'watchlist.page.fairValue.byThesis:{"count":1}, watchlist.page.fairValue.byEngine:{"count":2}',
            covered: 3,
        });
        expect(json).toContain(JSON.stringify(`watchlist.page.overview.sourceNote:${source}`));
    });
});
