import { beforeEach, describe, expect, it, vi } from 'vitest';

// Escenarios de /watchlist: filas con y sin dato, fuera del master, fallo de
// entrada, rangos de valor, orden por columna y paginación.
const m = vi.hoisted(() => ({
  dated: vi.fn(),
  state: vi.fn(),
  entry: vi.fn(),
  monitor: vi.fn(),
  basics: vi.fn(),
  profile: vi.fn(),
  dca: vi.fn(),
  fx: vi.fn(),
  coverage: vi.fn(),
}));
vi.mock('@/lib/actions/watchlist-new-13f.actions', () => ({ getWatchlistNew13f: async () => ({ items: [], unavailable: false }) }));
vi.mock('@/lib/market/dated-change', () => ({ fetchDatedChanges: m.dated }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({ id: 'u1' }) }));
vi.mock('@/lib/i18n/server', () => ({
  getT: async () => (key: string, p?: Record<string, unknown>) => (p?.date ? `${key}:${p.date}` : key),
  getLocale: async () => 'es',
  getFormat: async () => ({
    formatMarketCap: String, formatMarketDate: (d: string) => d, formatNumber: String, formatPercent: String,
    formatPrice: (n: number) => `$${n}`, na: 'N/D',
  }),
}));
vi.mock('@/lib/actions/watchlist.actions', () => ({
  getWatchlistState: m.state,
  getWatchlistThesisCoverage: m.coverage,
  getWatchlistEntryData: m.entry,
  getWatchlistMonitor: m.monitor,
}));
vi.mock('@/lib/actions/market-workspace.actions', () => ({
  getResearchCompaniesBasics: m.basics,
  getResearchCompanyBasics: async () => null,
}));
vi.mock('@/lib/actions/finnhub.actions', () => ({ getProfile: m.profile }));
vi.mock('@/lib/actions/portfolio.actions', () => ({ getPortfolioFxContext: m.fx }));
vi.mock('@/lib/actions/dca-signals.actions', () => ({ getDcaSignals: m.dca }));

type El = { type?: unknown; props?: Record<string, unknown> };
function find(node: unknown, name: string, out: El[] = []): El[] {
  if (Array.isArray(node)) node.forEach((n) => find(n, name, out));
  else if (node && typeof node === 'object') {
    const el = node as El;
    if (typeof el.type === 'function' && (el.type as { name?: string }).name === name) out.push(el);
    if (el.props) Object.values(el.props).forEach((v) => find(v, name, out));
  }
  return out;
}
function order(node: unknown, out: string[] = []): string[] {
  if (Array.isArray(node)) node.forEach((n) => order(n, out));
  else if (node && typeof node === 'object') {
    const el = node as El;
    if (el.props?.as === 'tr' && typeof el.props.symbol === 'string') out.push(el.props.symbol);
    if (el.props) Object.values(el.props).forEach((v) => order(v, out));
  }
  return out;
}
function attrValues(node: unknown, name: string, out: unknown[] = []): unknown[] {
  if (Array.isArray(node)) node.forEach((n) => attrValues(n, name, out));
  else if (node && typeof node === 'object') {
    const el = node as El;
    if (el.props && name in el.props) out.push(el.props[name]);
    if (el.props) Object.values(el.props).forEach((v) => attrValues(v, name, out));
  }
  return out;
}
// Texto visible real: solo children, concatenados SIN separador, para que
// una etiqueta JSX `· {etiqueta}` se lea como "· Finnhub" (con text() y su
// separador '|' el mutante nunca casaba y la guarda era vacia).
function rawText(node: unknown): string {
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) return node.map(rawText).join('');
  if (node && typeof node === 'object') {
    const el = node as El;
    return el.props ? rawText(el.props.children) : '';
  }
  return '';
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

const full = (symbol: string, price: number, extra: Record<string, unknown> = {}) => ({
  symbol, name: symbol, exchange: 'NASDAQ', currency: 'USD', price, change: 1, changePercent: price / 10,
  marketCap: price * 1000, marketCapDerived: false, peRatio: price / 5, peKind: 'fy', peSource: 'x',
  priceKind: 'live', priceAsOf: null, quoteSymbol: symbol, metricsNotApplicable: false, ...extra,
});
const empty = (symbol: string) => full(symbol, 0, { price: null, change: null, changePercent: null, marketCap: null, peRatio: null, peKind: null, priceKind: null });
const item = (symbol: string) => ({ symbol, addedAt: new Date(0), analysis: null });
const basic = (s: string) => ({ name: s, exchange: 'NASDAQ', currency: 'USD' });


async function resolveMonitor(node: unknown): Promise<any> {
  if (Array.isArray(node)) return Promise.all(node.map(resolveMonitor));
  if (!node || typeof node !== 'object') return node;
  const el = node as El;
  if (typeof el.type === 'function' && el.type.name === 'MonitorStockStream') return resolveMonitor(await el.type(el.props));
  if (!el.props) return node;
  return {...el, props: Object.fromEntries(await Promise.all(Object.entries(el.props).map(async ([key,value]) => [key, key === 'children' || key === 'fallback' ? await resolveMonitor(value) : value])))};
}

async function render(searchParams: Record<string, string> = {}) {
  const { default: Page } = await import('@/app/(root)/watchlist/page');
  return resolveMonitor(await Page({ searchParams: Promise.resolve(searchParams) }));
}

beforeEach(() => {
  vi.resetAllMocks();
  m.dated.mockResolvedValue({});
  m.monitor.mockResolvedValue({ items: {}, earningsStatus: 'ok' });
  m.basics.mockImplementation(async (symbols: string[]) => Object.fromEntries(symbols.map((s) => [s, basic(s)])));
  m.profile.mockResolvedValue(null);
  m.fx.mockResolvedValue({ fxRates: [], baseCurrency: 'EUR' });
  m.coverage.mockResolvedValue({ coverage: null, unavailable: true });
  m.dca.mockResolvedValue({ data: null, unavailable: true });
  m.entry.mockImplementation(async (symbol: string) => full(symbol, 100));
});

describe('/watchlist escenarios', () => {
  it('metadatos', async () => {
    const { generateMetadata } = await import('@/app/(root)/watchlist/page');
    expect(await generateMetadata()).toMatchObject({ title: 'watchlist.page.overview.listTitle' });
  });

  it('con filas conserva las lecturas de cobertura y divisa de objetivos', async () => {
    m.state.mockResolvedValue({ items: [item('MSFT')], unavailable: false });
    const page = await render();
    expect(order(page)).toEqual(['MSFT']);
    expect(m.fx).toHaveBeenCalledExactlyOnceWith('u1');
    expect(m.coverage).toHaveBeenCalledOnce();
  });

  it.each([false, true])('sin filas no hay salto a fichas (unavailable: %s)', async (unavailable) => {
    m.state.mockResolvedValue({ items: [], unavailable });
    const page = await render();
    expect(order(page)).toEqual([]);
    expect(attrValues(page, 'href')).not.toContain('#watchlist-fichas');
    expect(attrValues(page, 'id')).not.toContain('watchlist-fichas');
    expect(m.fx).not.toHaveBeenCalled();
    expect(m.coverage).not.toHaveBeenCalled();
    expect(m.dca).toHaveBeenCalledOnce();
  });

  it('el primer enlace salta a las fichas, sin duplicarlas ni quitar la ordenación', async () => {
    m.state.mockResolvedValue({ items: ['AAA', 'BBB'].map(item), unavailable: false });
    const page = await render({ sort: 'symbol', dir: 'desc' });
    const links = attrValues(page, 'href');
    expect(links[0]).toBe('#watchlist-fichas');
    expect(links.filter((href) => href === '#watchlist-fichas')).toHaveLength(1);
    expect(attrValues(page, 'id').filter((id) => id === 'watchlist-fichas')).toHaveLength(1);
    expect(links).toContain('/watchlist?sort=symbol&dir=asc');
    expect(order(page)).toEqual(['BBB', 'AAA']);
  });

  it('IAW-14 v2: orden y paginación NO llevan cols (un cols en el href nace obsoleto; la elección la conserva el picker)', async () => {
    m.state.mockResolvedValue({ items: Array.from({ length: 20 }, (_, i) => item(`T${String(i).padStart(2, '0')}`)), unavailable: false });
    const page = await render({ sort: 'symbol', dir: 'asc', cols: 'price,pe' });
    const links = attrValues(page, 'href') as string[];
    // El cols de la URL de entrada no se copia a los destinos: tras elegir
    // otras columnas en cliente, ese valor ya sería incorrecto (auditoría).
    expect(links).toContain('/watchlist?sort=symbol&dir=desc');
    const next = links.find((href) => typeof href === 'string' && href.includes('page=2'));
    expect(next).not.toContain('cols=');
    expect(next).toContain('sort=symbol');
    const dirty = await render({ sort: 'symbol', cols: 'price,inventada' });
    const dirtyLinks = attrValues(dirty, 'href') as string[];
    expect(dirtyLinks).toContain('/watchlist?sort=symbol&dir=asc');
    expect(dirtyLinks.join(' ')).not.toContain('inventada');
  });

  it('fallo de backend: la fila caída declara «sin datos» (nunca 0 ni precio viejo como fresco) y la lista no disponible avisa', async () => {
    m.state.mockResolvedValue({ items: ['BOOM', 'AAPL'].map(item), unavailable: false });
    m.entry.mockImplementation(async (symbol: string) => {
      if (symbol === 'BOOM') throw new Error('backend caído');
      return full(symbol, 100);
    });
    // Con orden por métrica las entradas se esperan (no hay fallback de
    // streaming): la fila sana pinta su precio y la caída declara su ausencia.
    const page = await render({ sort: 'price' });
    expect(text(page)).toContain('watchlist.page.noData');
    expect(text(page)).toContain('$100');
    // Y cuando toda la lista no está disponible, el aviso ámbar se muestra.
    m.state.mockResolvedValue({ items: [], unavailable: true });
    expect(text(await render())).toContain('watchlist.page.unavailable');
  });

  it('filas mixtas: fuera del master, fallo, rangos, notas de resultados y DCA', async () => {
    m.state.mockResolvedValue({ items: ['AAPL', 'ZZZZ', 'BOOM', 'EMPT'].map(item), unavailable: false });
    m.basics.mockResolvedValue({ AAPL: basic('AAPL'), BOOM: basic('BOOM'), EMPT: basic('EMPT') });
    m.profile.mockResolvedValue({});
    m.entry.mockImplementation(async (symbol: string) => {
      if (symbol === 'BOOM') throw new Error('x');
      if (symbol === 'ZZZZ') return empty('ZZZZ');
      if (symbol === 'EMPT') return empty('EMPT');
      return full(symbol, 100);
    });
    m.monitor.mockResolvedValue({
      items: {
        AAPL: { next_earnings_date: '2026-12-01', next_earnings_source: 'nasdaq', fair_value: 120, fair_value_publishable: true, fair_value_ratio: 1.2, valuation_rank: { quintile: 1, cheaper_than_pct: 90, peers: 40, evidence: { rest_beat_spy_12m: 1 } }, fair_value_source: 'tesis' },
        EMPT: { fair_value: 80, fair_value_publishable: true, fair_value_ratio: 0.8, valuation_rank: { quintile: 5, cheaper_than_pct: 5, peers: 40 }, fair_value_source: 'motor' },
      },
      earningsStatus: 'partial',
    });
    m.dca.mockResolvedValue({ data: { items: [{ symbol: 'AAPL', company_name: 'Apple', sources: [], in_watchlist: true, in_portfolio: false, min_level_override: null, effective_min_level: 2, alerts_on: true, state: null }], signal_months: 24 }, unavailable: false });
    const page = await render();
    expect(order(page).join(',')).toBe('AAPL,ZZZZ,BOOM,EMPT');
    expect(text(page)).toContain('watchlist.page.earningsPartial');
    m.monitor.mockResolvedValue({ items: {}, earningsStatus: 'unavailable' });
    expect(text(await render())).toContain('watchlist.page.earningsUnavailable');
  });

  it('dato en timeout: la entrada vacía cede al cierre datado', async () => {
    vi.useFakeTimers();
    try {
      m.state.mockResolvedValue({ items: [item('SLOW')], unavailable: false });
      m.entry.mockReturnValue(new Promise(() => {}));
      m.dated.mockResolvedValue({ SLOW: { price: 5, currency: 'USD', change: 0, changePercent: 0, previousClose: 5, date: null } });
      const promise = render({ sort: 'price' });
      await vi.advanceTimersByTimeAsync(3500);
      const page = await promise;
      expect(text(page)).toContain('watchlist.page.closeUndated');
    } finally {
      vi.useRealTimers();
    }
  });

  it.each([
    ['symbol', 'asc', 'A,B,C'], ['symbol', 'desc', 'C,B,A'], ['price', 'asc', 'A,B,C'], ['price', 'desc', 'C,B,A'],
    ['change', 'desc', 'C,B,A'], ['marketCap', 'asc', 'A,B,C'], ['pe', 'desc', 'C,B,A'], ['earnings', 'asc', 'B,A,C'],
    ['bogus', 'asc', 'B,A,C'],
  ])('orden %s %s -> %s', async (sort, dir, expected) => {
    m.state.mockResolvedValue({ items: ['B', 'A', 'C'].map(item), unavailable: false });
    m.entry.mockImplementation(async (symbol: string) => full(symbol, symbol.charCodeAt(0)));
    m.monitor.mockResolvedValue({ items: { A: { next_earnings_date: '2026-01-02' }, B: { next_earnings_date: '2026-01-01' } }, earningsStatus: 'ok' });
    const page = await render({ sort, dir });
    expect(order(page).join(',')).toBe(expected);
  });

  it('paginación: 30 símbolos, página 2, página inválida y página fuera de rango', async () => {
    const items = Array.from({ length: 30 }, (_, i) => item(`S${i}`));
    m.state.mockResolvedValue({ items, unavailable: false });
    const p2 = await render({ page: '2' });
    expect(find(p2, 'DatedRow').length).toBe(12);
    const names = (a: number, b: number) => Array.from({ length: b - a + 1 }, (_, i) => `S${a + i}`).join(',');
    expect(order(p2).join(',')).toBe(names(12, 23));
    expect(order(await render({ page: 'abc' })).join(',')).toBe(names(0, 11));
    expect(order(await render({ page: '99' })).join(',')).toBe(names(24, 29));
    m.entry.mockImplementation(async (symbol: string) => full(symbol, Number(symbol.slice(1)) + 1));
    expect(order(await render({ page: '2', sort: 'price', dir: 'asc' })).join(',')).toBe(names(12, 23));
  });

  it('el PER no muestra etiqueta visible de fuente; la procedencia queda en el title (TTM, FY y N/D)', async () => {
    // La fixture lleva peSourceLabel DE VERDAD: si la UI vuelve a pintar la
    // etiqueta (mutante = reintroducir los spans de main en tarjeta o tabla),
    // este test se pone rojo. Verificado con ambos mutantes por separado.
    m.state.mockResolvedValue({ items: [item('TTM1'), item('FY1'), item('ND1')], unavailable: false });
    m.entry.mockImplementation(async (symbol: string) => {
      if (symbol === 'TTM1') return full(symbol, 100, { peKind: 'ttm', peSource: 'Finnhub TTM', peSourceLabel: 'Finnhub' });
      if (symbol === 'FY1') return full(symbol, 200, { peKind: 'fy', peSource: 'Finnhub FY', peSourceLabel: 'Finnhub' });
      return full(symbol, 0, {
        price: null, change: null, changePercent: null, marketCap: null,
        peRatio: null, peKind: null, peSource: null, metricsNotApplicable: true,
      });
    });
    const tree = await render();
    // Las filas llegan por streaming (EntryRowStream, una por empresa y
    // vista: tarjeta móvil + fila de tabla) y dentro van en DatedRow: hay
    // que resolver ambas capas para ver lo pintado; el árbol crudo solo
    // envuelve promesas.
    const streams = find(tree, 'EntryRowStream');
    expect(streams).toHaveLength(3);
    const streamed = await Promise.all(streams.map((s) => (s.type as (p: unknown) => Promise<unknown>)(s.props)));
    const rows = find(streamed, 'DatedRow');
    expect(rows).toHaveLength(3);
    const painted = await Promise.all(rows.map((r) => (r.type as (p: unknown) => Promise<unknown>)(r.props).then(resolveMonitor)));
    // Ninguna etiqueta visible de proveedor junto al PER, ni en tarjeta ni en tabla.
    const visible = painted.map(rawText).join('');
    expect(visible).not.toContain('· Finnhub');
    // La procedencia sigue en el title de la celda del PER (TTM y FY).
    const titles = painted.flatMap((r) => attrValues(r, 'title'));
    expect(titles).toContain('watchlist.page.peTtm · Finnhub TTM');
    expect(titles).toContain('watchlist.page.peFy · Finnhub FY');
    // N/D sin cobertura: el title explica por que no hay metricas.
    expect(titles).toContain('watchlist.page.noMetricsTitle');
  });

  it('variación: tono por regla redondeada y flecha solo si hay dirección real', async () => {
    // Un 0,004 se pinta «0,00 %»: gris y SIN flecha de dirección. Desde
    // 0,005 (ya se ve «0,01 %») el tono y la flecha vuelven.
    m.state.mockResolvedValue({ items: ['PLANO', 'SUBE', 'BAJA'].map(item), unavailable: false });
    m.entry.mockImplementation(async (symbol: string) =>
      full(symbol, 100, { changePercent: symbol === 'PLANO' ? 0.004 : symbol === 'SUBE' ? 0.005 : -0.005 }));
    const page = await render();
    const streams = await Promise.all(find(page, 'EntryRowStream').map((s) => (s.type as (p: unknown) => Promise<unknown>)(s.props)));
    const dated = find(streams, 'DatedRow');
    const rows: Record<string, unknown> = {};
    for (const r of dated) rows[(r.props as { stock: { symbol: string } }).stock.symbol] = await (r.type as (p: unknown) => Promise<unknown>)(r.props);

    const toneAndIcons = (symbol: string) => {
      let tone = '';
      const icons: string[] = [];
      const walk = (node: unknown): void => {
        if (Array.isArray(node)) return node.forEach(walk);
        if (!node || typeof node !== 'object') return;
        const el = node as { type?: unknown; props?: Record<string, unknown> };
        const cls = typeof el.props?.className === 'string' ? el.props.className : '';
        if (cls.includes('xl:justify-end')) tone = cls;
        const display = (el.type as { displayName?: string } | null)?.displayName;
        if (display === 'TrendingUp' || display === 'TrendingDown') icons.push(display);
        if (el.props) Object.values(el.props).forEach(walk);
      };
      walk(rows[symbol]);
      return { tone, icons };
    };

    expect(toneAndIcons('PLANO').tone).toContain('text-gray-500');
    expect(toneAndIcons('PLANO').icons).toEqual([]);
    expect(toneAndIcons('SUBE').tone).toContain('text-good');
    expect(toneAndIcons('SUBE').icons).toEqual(['TrendingUp']);
    expect(toneAndIcons('BAJA').tone).toContain('text-bad');
    expect(toneAndIcons('BAJA').icons).toEqual(['TrendingDown']);
  });

  it('DatedRow tolera que la promesa de cierres falle y un precio en vivo manda', async () => {
    m.state.mockResolvedValue({ items: [item('AAPL')], unavailable: false });
    m.dated.mockReturnValue(Promise.reject(new Error('caído')));
    const page = await render();
    const streams = find(page, 'EntryRowStream');
    const streamed = await Promise.all(streams.map((s) => (s.type as (p: unknown) => Promise<unknown>)(s.props)));
    const rows = find(streamed, 'DatedRow');
    const fn = rows[0].type as (p: unknown) => Promise<unknown>;
    expect(text(await fn(rows[0].props))).not.toContain('watchlist.page.closeOn');
    const gridHost = await Promise.all(find(page, 'StocksStream').map((s) => (s.type as (p: unknown) => Promise<unknown>)(s.props)));
    // El grid cuelga del MonitorStockStream (render prop de monitorEl):
    // hay que resolver esa capa para que el árbol contenga DatedValuationGrid.
    const monitorStream = find(gridHost, 'MonitorStockStream')[0];
    const monitorTree = await (monitorStream.type as (p: unknown) => Promise<unknown>)(monitorStream.props);
    const grid = find(monitorTree, 'DatedValuationGrid')[0];
    expect(await (grid.type as (p: unknown) => Promise<unknown>)(grid.props)).toBeTruthy();
    // live manda sobre el cierre datado
    m.dated.mockResolvedValue({ AAPL: { price: 1, currency: 'USD', change: 0, changePercent: 0, previousClose: 1, date: '2026-11-06' } });
    const page2 = await render();
    const streamed2 = await Promise.all(find(page2, 'EntryRowStream').map((s) => (s.type as (p: unknown) => Promise<unknown>)(s.props)));
    const r2 = find(streamed2, 'DatedRow')[0];
    expect(text(await (r2.type as (p: unknown) => Promise<unknown>)(r2.props))).not.toContain('closeOn:2026-11-06');
  });
});
