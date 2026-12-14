import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

// /watchlist no debe esperar a la cadena de cotizacion por fila
// (getWatchlistEntryData: Finnhub -> respaldo Yahoo, presupuesto de 3 s por
// simbolo) para devolver el documento. Medido en prod (rendimiento movil,
// 2026-11-14): primera empresa a 7,5 s, LCP 10 s. La fila pinta al momento
// con los basics del master (nombre/bolsa/divisa) y los datos vivos llegan
// por streaming dentro de su <Suspense>, como ya hacen el cierre datado
// (DatedRow), el badge «No encontrado» y el panel DCA. El estado final no
// cambia; nunca se pinta un valor vivo sin su fecha/estado y el fallback
// explicito es «sin datos».
const m = vi.hoisted(() => ({
  dated: vi.fn(),
  entry: vi.fn(),
  state: vi.fn(),
}));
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
  getWatchlistMonitor: async () => ({ items: {}, earningsStatus: 'ok' }),
}));
vi.mock('@/lib/actions/market-workspace.actions', () => ({
  getResearchCompaniesBasics: async (symbols: string[]) =>
    Object.fromEntries(symbols.map((s) => [s, { name: s === 'AAPL' ? 'Apple' : s, exchange: 'NASDAQ', currency: 'USD' }])),
  getResearchCompanyBasics: async () => null,
}));
vi.mock('@/lib/actions/finnhub.actions', () => ({ getProfile: async () => null }));
vi.mock('@/lib/actions/portfolio.actions', () => ({ getPortfolioFxContext: async () => ({ fxRates: {}, baseCurrency: 'EUR' }) }));
vi.mock('@/lib/actions/dca-signals.actions', () => ({ getDcaSignals: async () => ({ data: null, unavailable: false }) }));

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
function text(node: unknown): string {
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) return node.map(text).join('|');
  if (node && typeof node === 'object') {
    const el = node as El;
    return el.props ? Object.values(el.props).map(text).join('|') : '';
  }
  return '';
}

// Import/transform time is not page data latency. Load the module before
// the streaming assertion's clock starts (cold VM imports can exceed 1s).
let WatchlistPage: typeof import('@/app/(root)/watchlist/page')['default'];
beforeAll(async () => {
  ({ default: WatchlistPage } = await import('@/app/(root)/watchlist/page'));
});

async function renderPage() {
  return WatchlistPage({ searchParams: Promise.resolve({}) });
}

describe('/watchlist con datos de entrada diferidos', () => {
  beforeEach(() => {
    m.state.mockResolvedValue({ items: [{ symbol: 'AAPL', addedAt: new Date(0), analysis: null }], unavailable: false });
  });

  it('devuelve la pagina con la cotizacion viva pendiente y la fila con basics del master', async () => {
    m.dated.mockResolvedValue({});
    m.entry.mockReturnValue(new Promise(() => {}));
    const page = await Promise.race([
      renderPage(),
      new Promise((resolve) => setTimeout(() => resolve('bloqueada'), 1000)),
    ]);
    expect(page).not.toBe('bloqueada');
    // La fila pinta con el nombre del master y fallback explicito «sin datos»,
    // nunca un precio fabricado ni una espera muda.
    expect(text(page)).toContain('Apple');
    expect(text(page)).toContain('watchlist.page.noData');
  });

  it('la cotizacion viva llega por streaming cuando la promesa resuelve', async () => {
    m.dated.mockResolvedValue({});
    m.entry.mockResolvedValue({
      symbol: 'AAPL', name: 'Apple', exchange: 'NASDAQ', currency: 'USD',
      price: 100, change: 1, changePercent: 1, marketCap: 1, peRatio: 10,
      priceKind: 'live', priceAsOf: null, quoteSymbol: null,
    });
    const page = await renderPage();
    const streams = find(page, 'EntryRowStream');
    expect(streams.length).toBe(1); // una fila por empresa (tabla responsiva única)
    const resolved = await (streams[0].type as (p: Record<string, unknown>) => Promise<unknown>)(streams[0].props ?? {});
    expect(text(resolved)).toContain('$100');
  });

  it.each(['2026-11-20', null, '2026-13-40'])('un cierre %s no cambia el signo ni la referencia de la fila al llegar o al ordenar', async (date) => {
    m.state.mockResolvedValue({ items: [{ symbol: 'MSFT', addedAt: new Date(0), analysis: null }], unavailable: false });
    m.dated.mockResolvedValue({ MSFT: { price: 480, change: 5, changePercent: 1.05, previousClose: 475, currency: 'USD', date } });
    m.entry.mockResolvedValue({ symbol: 'MSFT', name: 'Microsoft', exchange: 'NASDAQ', currency: 'USD',
      price: 428.19, change: -11.72, changePercent: -2.66, previousClose: 439.91, marketCap: null, peRatio: null,
      priceKind: 'close', priceAsOf: '2026-12-14', priceSource: 'Yahoo Finance', quoteSymbol: 'MSFT' });
    const resolveStream = (el: El) => (el.type as (p: Record<string, unknown>) => Promise<unknown>)(el.props ?? {});
    const row = await resolveStream(find(await renderPage(), 'EntryRowStream')[0]);
    const streamed = await resolveStream(find(row, 'DatedRow')[0]);
    const sorted = await WatchlistPage({ searchParams: Promise.resolve({ sort: 'change' }) });
    for (const rendered of [text(streamed), text(sorted)]) {
      expect(rendered).toContain('$428.19');
      expect(rendered).toContain('watchlist.page.closeOn:2026-12-14');
      expect(rendered).toContain('research.headerQuote.previousClose: $439.91');
      expect(rendered).toContain('-2.66');
      expect(rendered).not.toContain('$480');
    }
  });

  // Contrato de orden declarado (decisión de diseño, 2026-11-14): sin orden
  // por métrica las filas mantienen el orden de la watchlist (recientes primero)
  // y se repintan en el sitio; una fila sin precio YA NO se hunde al final.
  // Antes la pagina esperaba todas las entradas y sortWatchlistRows la
  // hundia; reordenar tras el pintado moveria filas bajo el dedo en movil.
  it('mantiene el orden de la watchlist aunque la primera fila no tenga precio', async () => {
    m.state.mockResolvedValue({
      items: [
        { symbol: 'NOPRICE', addedAt: new Date(0), analysis: null },
        { symbol: 'WITHPRICE', addedAt: new Date(1), analysis: null },
      ],
      unavailable: false,
    });
    m.dated.mockResolvedValue({});
    m.entry.mockImplementation(async (symbol: string) =>
      symbol === 'NOPRICE'
        ? { symbol, name: symbol, exchange: 'NASDAQ', currency: 'USD', price: null, change: null, changePercent: null, marketCap: null, peRatio: null, priceKind: null, priceAsOf: null, quoteSymbol: null }
        : { symbol, name: symbol, exchange: 'NASDAQ', currency: 'USD', price: 100, change: 1, changePercent: 1, marketCap: 1, peRatio: 10, priceKind: 'live', priceAsOf: null, quoteSymbol: null });
    const page = await renderPage();
    // Una fila por empresa (tabla responsiva única, 2026-11-14), siempre en
    // orden de la watchlist: NOPRICE primero, con su «sin datos» explicito,
    // y WITHPRICE detras con su cotizacion. El hundido de N/D no vuelve a ocurrir.
    const streams = find(page, 'EntryRowStream');
    expect(streams).toHaveLength(2);
    const painted = await Promise.all(streams.map((s) => (s.type as (p: Record<string, unknown>) => Promise<unknown>)(s.props ?? {})));
    expect(text(painted[0])).toContain('NOPRICE');
    expect(text(painted[0])).toContain('watchlist.page.noData');
    expect(text(painted[1])).toContain('WITHPRICE');
    expect(text(painted[1])).toContain('$100');
  });
});
