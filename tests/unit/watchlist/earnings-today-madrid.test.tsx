import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

// «Resultados hoy/mañana» y la antigüedad de sesión de una fila deben usar el
// «hoy» del usuario (Europe/Madrid, como /calendar/resultados y la tira de
// Inicio), no el día UTC: entre las 00:00 y la 01:00 (CET) el día UTC va un
// día por detrás y unos resultados de HOY se anunciaban «mañana».
const m = vi.hoisted(() => ({
  dated: vi.fn(),
  dca: vi.fn(),
  monitor: vi.fn(),
  basics: vi.fn(),
  entry: vi.fn(),
  state: vi.fn(),
}));
vi.mock('@/lib/actions/watchlist-new-13f.actions', () => ({ getWatchlistNew13f: async () => ({ items: [], unavailable: false }) }));
vi.mock('@/lib/market/dated-change', () => ({ fetchDatedChanges: m.dated }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({ id: 'u1' }) }));
vi.mock('@/lib/i18n/server', () => ({
  getT: async () => (key: string, p?: { date?: string }) => (p?.date ? `${key}:${p.date}` : key),
  getLocale: async () => 'es',
  getFormat: async () => ({
    formatMarketCap: String, formatMarketDate: (d: string) => d, formatNumber: String, formatPercent: String,
    formatPrice: (n: number) => `$${n}`, na: 'N/D',
  }),
}));
vi.mock('@/lib/actions/watchlist.actions', () => ({
  getWatchlistState: m.state,
  getWatchlistThesisCoverage: async () => ({ coverage: null, unavailable: true }),
  getWatchlistEntryData: m.entry,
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
function find(node: unknown, name: string, out: El[] = []): El[] {
  if (Array.isArray(node)) node.forEach((n) => find(n, name, out));
  else if (node && typeof node === 'object') {
    const el = node as El;
    if (typeof el.type === 'function' && el.type.name === name) out.push(el);
    if (el.props) Object.values(el.props).forEach((v) => find(v, name, out));
  }
  return out;
}

const resolveStreamText = (node: unknown): string => {
  if (node === null || node === undefined || typeof node === 'boolean') return '';
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) return node.map(resolveStreamText).join(' ');
  const props = (node as El).props;
  return props ? Object.values(props).map(resolveStreamText).join(' ') : '';
};
const visible = resolveStreamText;

let WatchlistPage: typeof import('@/app/(root)/watchlist/page')['default'];
beforeAll(async () => {
  ({ default: WatchlistPage } = await import('@/app/(root)/watchlist/page'));
});

// 00:30 en Madrid del 16 de diciembre: en UTC todavía es 15.
const NOW_UTC = '2026-12-15T23:30:00Z';

async function renderedMonitorJson() {
  const page = await WatchlistPage({ searchParams: Promise.resolve({}) });
  const pieces = find(page, 'MonitorStockStream');
  const resolved = await Promise.all(pieces.map((el) => (el.type as (props: unknown) => Promise<unknown>)(el.props)));
  return JSON.stringify(resolved);
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.useFakeTimers({ now: new Date(NOW_UTC) });
  m.state.mockResolvedValue({ items: [{ symbol: 'AAPL', addedAt: new Date(0), analysis: null }], unavailable: false });
  m.basics.mockResolvedValue({ AAPL: { name: 'Apple', exchange: 'NASDAQ', currency: 'USD' } });
  m.entry.mockImplementation(async (symbol: string) => ({ symbol, name: 'Apple', exchange: 'NASDAQ', currency: 'USD', price: 100, change: 1, changePercent: 1, marketCap: 1, peRatio: 10, priceKind: 'live', priceAsOf: null, quoteSymbol: null }));
  m.dated.mockResolvedValue({});
  m.dca.mockResolvedValue({ data: null, unavailable: false });
});

afterEach(() => {
  vi.useRealTimers();
});

describe('«hoy» de la watchlist es el del usuario (Europe/Madrid), no el UTC', () => {
  it('unos resultados del 16 se anuncian «hoy» a las 00:30 en Madrid aunque en UTC siga siendo 15', async () => {
    m.monitor.mockResolvedValue({ items: { AAPL: { low_52w: 90, high_52w: 120, low_52w_sessions: 230, change_1y_pct: 0, currency: 'USD', next_earnings_date: '2026-12-16', next_earnings_source: 'NASDAQ' } }, earningsStatus: 'ok' });
    const json = await renderedMonitorJson();
    expect(json).toContain('watchlist.page.overview.earningsToday');
    expect(json).not.toContain('watchlist.page.overview.earningsTomorrow');
  });

  it('unos resultados del 15 ya pasados a las 00:30 en Madrid no se anuncian como «hoy»', async () => {
    m.monitor.mockResolvedValue({ items: { AAPL: { low_52w: 90, high_52w: 120, low_52w_sessions: 230, change_1y_pct: 0, currency: 'USD', next_earnings_date: '2026-12-15', next_earnings_source: 'NASDAQ' } }, earningsStatus: 'ok' });
    const json = await renderedMonitorJson();
    expect(json).not.toContain('watchlist.page.overview.earningsToday');
    expect(json).not.toContain('watchlist.page.overview.earningsTomorrow');
  });

  it('la antigüedad de una sesión se mide también contra el día del usuario', async () => {
    m.entry.mockImplementation(async (symbol: string) => ({ symbol, name: 'Apple', exchange: 'NASDAQ', currency: 'USD', price: 100, change: 1, changePercent: 1, marketCap: 1, peRatio: 10, priceKind: 'close', priceAsOf: '2026-12-12', quoteSymbol: null }));
    m.monitor.mockResolvedValue({ items: {}, earningsStatus: 'ok' });
    const page = await WatchlistPage({ searchParams: Promise.resolve({}) });
    const rows = find(page, 'EntryRowStream');
    const resolvedRows = await Promise.all(rows.map((el) => (el.type as (props: unknown) => Promise<unknown>)(el.props)));
    const dated = resolvedRows.flatMap((row) => find(row, 'DatedRow'));
    const painted = await Promise.all(dated.map((el) => (el.type as (props: unknown) => Promise<unknown>)(el.props)));
    // Madrid 16 dic menos sesión 12 dic = 4 días: aviso de sesión antigua.
    // Con el día UTC (15) serían 3 y el aviso no saldría.
    expect(visible([resolvedRows, painted])).toContain('watchlist.page.sessionAge');
  });
});
