import { beforeAll, describe, expect, it, vi } from 'vitest';

// La reserva de la franja del resumen (rankSummarySlot) estabiliza el header
// de /watchlist (CLS 0.164-0.176 medido en prod, 17-nov-2026): visible
// mientras el monitor streamea, se queda cuando no hay ranks validos
// (devolver null colapsaba la reserva y el contenido subia al resolver el
// stream) y no existe cuando la watchlist esta vacia (ahi se sabe sin el
// stream que no habra franja).
const m = vi.hoisted(() => ({
  dated: vi.fn(),
  dca: vi.fn(),
  monitor: vi.fn(),
  basics: vi.fn(),
  state: vi.fn(),
}));
vi.mock('@/lib/actions/watchlist-new-13f.actions',()=>({getWatchlistNew13f:async()=>({items:[],unavailable:false})}));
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
  getWatchlistState: m.state,
  getWatchlistThesisCoverage: async () => ({ coverage: null, unavailable: true }),
  getWatchlistEntryData: async (symbol: string) => ({ symbol, name: 'Apple', exchange: 'NASDAQ', currency: 'USD', price: 100, change: 1, changePercent: 1, marketCap: 1, peRatio: 10, priceKind: 'live', priceAsOf: null, quoteSymbol: null }),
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

const ONE_STOCK = { items: [{ symbol: 'AAPL', addedAt: new Date(0), analysis: null }], unavailable: false };

let WatchlistPage: typeof import('@/app/(root)/watchlist/page')['default'];
beforeAll(async () => {
  ({ default: WatchlistPage } = await import('@/app/(root)/watchlist/page'));
});

function hasClass(node: unknown, cls: string, seen = new Set<object>()): boolean {
  if (Array.isArray(node)) return node.some((n) => hasClass(n, cls, seen));
  if (!node || typeof node !== 'object') return false;
  if (seen.has(node)) return false;
  seen.add(node);
  const el = node as El;
  if (typeof el.props?.className === 'string' && el.props.className.includes(cls)) return true;
  return Object.values(el.props ?? {}).some((v) => hasClass(v, cls, seen));
}

async function renderPage() {
  return WatchlistPage({ searchParams: Promise.resolve({}) });
}

async function resolveSummaryStream(page: unknown) {
  const stream = find(page, 'MonitorStockStream')[0];
  return (stream.type as (props: unknown) => Promise<unknown>)(stream.props);
}

describe('rank summary slot (sin CLS en ningun desenlace)', () => {
  it('reserva el slot mientras el monitor streamea (fallback)', async () => {
    m.state.mockResolvedValue(ONE_STOCK);
    m.basics.mockResolvedValue({ AAPL: { name: 'Apple', exchange: 'NASDAQ', currency: 'USD' } });
    m.dated.mockResolvedValue({}); m.dca.mockResolvedValue({ data: null, unavailable: false });
    m.monitor.mockReturnValue(new Promise(() => {}));
    const page = await renderPage();
    expect(find(page, 'MonitorStockStream').length).toBeGreaterThan(0);
    expect(hasClass(page, 'min-h-20')).toBe(true);
  });

  it('mantiene el slot (no null) cuando el monitor resuelve sin ranks validos', async () => {
    m.state.mockResolvedValue(ONE_STOCK);
    m.basics.mockResolvedValue({ AAPL: { name: 'Apple', currency: 'USD' } });
    m.dated.mockResolvedValue({}); m.dca.mockResolvedValue({ data: null, unavailable: false });
    m.monitor.mockResolvedValue({ items: {}, earningsStatus: 'ok' });
    const page = await renderPage();
    const resolved = await resolveSummaryStream(page);
    const json = JSON.stringify(resolved);
    expect(json).toContain('min-h-20');
    expect(json).not.toContain('watchlist.page.fairValue.summary');
  });

  it('pinta la franja cuando hay ranks validos', async () => {
    m.state.mockResolvedValue(ONE_STOCK);
    m.basics.mockResolvedValue({ AAPL: { name: 'Apple', currency: 'USD' } });
    m.dated.mockResolvedValue({}); m.dca.mockResolvedValue({ data: null, unavailable: false });
    m.monitor.mockResolvedValue({ items: { AAPL: { fair_value: 120, fair_value_publishable: true, fair_value_ratio: 1.2, valuation_rank: { quintile: 1, cheaper_than_pct: 90, peers: 40 }, fair_value_source: 'tesis' } }, earningsStatus: 'ok' });
    const page = await renderPage();
    const resolved = await resolveSummaryStream(page);
    expect(JSON.stringify(resolved)).toContain('watchlist.page.fairValue.summary');
  });

  it('distingue un puesto calculado con valor orientativo de una cifra publicable y vigente', async () => {
    const symbols = Array.from({ length: 16 }, (_, i) => `TEST${i}`);
    m.state.mockResolvedValue({ items: symbols.map((symbol) => ({ ...ONE_STOCK.items[0], symbol })), unavailable: false });
    m.basics.mockResolvedValue({});
    m.dated.mockResolvedValue({}); m.dca.mockResolvedValue({ data: null, unavailable: false });
    const rank = { quintile: 1, cheaper_than_pct: 90, peers: 40 };
    m.monitor.mockResolvedValue({ items: Object.fromEntries(symbols.map((symbol, i) => [symbol, i < 9 ? {
      fair_value: 130, fair_value_publishable: i < 7, fair_value_source: i < 7 ? 'motor' : 'motor_orientativo',
      ...(i < 7 ? { valuation_side: 'infravalorada' } : {}), valuation_rank: rank,
    } : {}])), earningsStatus: 'ok' });
    const page = await renderPage();
    const resolved = await resolveSummaryStream(page);
    expect(JSON.stringify(resolved)).toContain(JSON.stringify('watchlist.page.fairValue.rankScope:{"ranked":9,"total":16}'));
    expect(JSON.stringify(resolved)).toContain(JSON.stringify('watchlist.page.fairValue.rankIndicativeMany:{"count":2}'));
    const overview = await Promise.all(find(page, 'MonitorStockStream').map((stream) => (stream.type as (props: unknown) => Promise<unknown>)(stream.props)));
    expect(JSON.stringify(overview)).toContain(JSON.stringify('watchlist.page.overview.coverage:{"covered":7,"total":16,"pct":"0.4375"}'));
  });

  it('la cabecera usa container queries (ancho disponible, no de ventana)', async () => {
    // El sidebar expandido resta 240px desde md: con breakpoints de ventana la
    // reserva quedaba corta y el boton se envolvia a 1024px de ventana.
    m.state.mockResolvedValue(ONE_STOCK);
    m.basics.mockResolvedValue({ AAPL: { name: 'Apple', exchange: 'NASDAQ', currency: 'USD' } });
    m.dated.mockResolvedValue({}); m.dca.mockResolvedValue({ data: null, unavailable: false });
    m.monitor.mockReturnValue(new Promise(() => {}));
    const page = await renderPage();
    expect(hasClass(page, '@container')).toBe(true);
    expect(hasClass(page, 'min-w-0 w-full')).toBe(true);
    expect(hasClass(page, '@min-[1216px]:min-h-5')).toBe(true);
  });

  it('no reserva nada con watchlist vacia (no hay stream ni slot)', async () => {
    m.state.mockResolvedValue({ items: [], unavailable: false });
    m.basics.mockResolvedValue({});
    m.dated.mockResolvedValue({}); m.dca.mockResolvedValue({ data: null, unavailable: false });
    m.monitor.mockResolvedValue({ items: {}, earningsStatus: 'ok' });
    const page = await renderPage();
    expect(find(page, 'MonitorStockStream')).toHaveLength(0);
    expect(hasClass(page, 'min-h-20')).toBe(false);
  });
});
