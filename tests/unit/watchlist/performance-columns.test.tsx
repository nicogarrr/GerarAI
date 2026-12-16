import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { TableHeader } from '@/components/ui/table';

// Columnas nuevas de /watchlist: 1M, 1A, distancia 52s y alerta por fila.
// Los porcentajes los calcula el backend (monitor); aquí se comprueba que la
// tabla/tarjeta los pinta, que los N/D van al final al ordenar y que la acción
// «Crear alerta» reutiliza QuickAlertButton sin duplicar el flujo.
const m = vi.hoisted(() => ({
  dated: vi.fn(),
  state: vi.fn(),
  entry: vi.fn(),
  monitor: vi.fn(),
  coverage: vi.fn(),
  fx: vi.fn(),
  basics: vi.fn(),
  profile: vi.fn(),
  dca: vi.fn(),
}));
vi.mock('@/lib/market/dated-change', () => ({ fetchDatedChanges: m.dated }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({ id: 'u1' }) }));
vi.mock('@/lib/i18n/server', () => ({
  getT: async () => (key: string, p?: Record<string, unknown>) => (p?.date ? `${key}:${p.date}` : key.startsWith('watchlist.page.thesisCoverage') ? `${key}:${JSON.stringify(p)}` : key),
  getLocale: async () => 'es',
  getFormat: async () => ({
    formatMarketCap: String,
    formatMarketDate: (d: string) => `fecha(${d})`,
    formatNumber: String,
    formatPercent: (n: number) => `pct(${n})`,
    formatPrice: (n: number) => `$${n}`,
    na: 'N/D',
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

function find(node: unknown, name: string | typeof TableHeader, out: El[] = []): El[] {
  if (Array.isArray(node)) node.forEach((n) => find(n, name, out));
  else if (node && typeof node === 'object') {
    const el = node as El;
    if (el.type === name || (typeof el.type === 'function' && (el.type as { name?: string }).name === name)) out.push(el);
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

function rawText(node: unknown): string {
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) return node.map(rawText).join('');
  if (node && typeof node === 'object') {
    const el = node as El;
    return el.props ? rawText(el.props.children) : '';
  }
  return '';
}

function byTestId(node: unknown, id: string, out: El[] = []): El[] {
  if (Array.isArray(node)) node.forEach((n) => byTestId(n, id, out));
  else if (node && typeof node === 'object') {
    const el = node as El;
    if (el.props?.['data-testid'] === id) out.push(el);
    if (el.props) Object.values(el.props).forEach((v) => byTestId(v, id, out));
  }
  return out;
}

async function resolveMonitor(node: unknown): Promise<unknown> {
  if (Array.isArray(node)) return Promise.all(node.map(resolveMonitor));
  if (!node || typeof node !== 'object') return node;
  const el = node as El;
  if (typeof el.type === 'function' && el.type.name === 'MonitorStockStream') {
    return resolveMonitor(await (el.type as (p: unknown) => Promise<unknown>)(el.props));
  }
  if (!el.props) return node;
  return {
    ...el,
    props: Object.fromEntries(await Promise.all(Object.entries(el.props).map(async ([key, value]) => [
      key,
      key === 'children' || key === 'fallback' ? await resolveMonitor(value) : value,
    ]))),
  };
}

async function paintDefault(tree: unknown): Promise<unknown> {
  const streams = find(tree, 'EntryRowStream');
  const streamed = await Promise.all(streams.map((s) => (s.type as (p: unknown) => Promise<unknown>)(s.props)));
  const rows = find(streamed, 'DatedRow');
  const painted = await Promise.all(rows.map((r) => (r.type as (p: unknown) => Promise<unknown>)(r.props)));
  return resolveMonitor(painted);
}

const full = (symbol: string, price: number, extra: Record<string, unknown> = {}) => ({
  symbol, name: symbol, exchange: 'NASDAQ', currency: 'USD', price, change: 1, changePercent: price / 10,
  marketCap: price * 1000, marketCapDerived: false, peRatio: price / 5, peKind: 'fy', peSource: 'x',
  priceKind: 'live', priceAsOf: null, quoteSymbol: symbol, metricsNotApplicable: false, ...extra,
});
const item = (symbol: string) => ({ symbol, addedAt: new Date(0), analysis: null });
const basic = (s: string) => ({ name: s, exchange: 'NASDAQ', currency: 'USD' });

// El import en frío de la página (RSC + Next) tarda más que el timeout de un
// test en máquinas lentas; se calienta fuera del reloj de cada caso.
beforeAll(async () => {
  await import('@/app/(root)/watchlist/page');
}, 120_000);

beforeEach(() => {
  vi.resetAllMocks();
  m.dated.mockResolvedValue({});
  m.coverage.mockResolvedValue({ coverage: null, unavailable: true });
  m.fx.mockResolvedValue({ fxRates: [], baseCurrency: 'EUR' });
  m.monitor.mockResolvedValue({ items: {}, earningsStatus: 'stored' });
  m.basics.mockImplementation(async (symbols: string[]) => Object.fromEntries(symbols.map((s) => [s, basic(s)])));
  m.profile.mockResolvedValue(null);
  m.dca.mockResolvedValue({ data: null, unavailable: true });
  m.entry.mockImplementation(async (symbol: string) => full(symbol, 100));
});

const PERF_ITEM = {
  low_52w: 50,
  low_52w_date: '2026-06-01',
  low_52w_sessions: 240,
  high_52w: 100,
  high_52w_date: '2026-11-01',
  last_close: 75,
  last_close_date: '2026-11-28',
  change_1m_pct: 10,
  change_1y_pct: -5,
  currency: 'USD',
  next_earnings_date: null,
  next_earnings_source: null,
  valuation_rank: null,
  fair_value_source: null,
};

describe('/watchlist columnas de seguimiento', () => {

  it.each(['added', 'symbol'])('con tres filas por %s, los placeholders no ocultan capitalización ni PER', async (sort) => {
    m.state.mockResolvedValue({ items: ['AAA', 'BBB', 'CCC'].map(item), unavailable: false });
    m.entry.mockImplementation(async (symbol: string) => full(symbol, 75));
    const { default: Page } = await import('@/app/(root)/watchlist/page');
    const page = await Page({ searchParams: Promise.resolve({ sort }) });
    const header = rawText(find(page, TableHeader));
    const cards = rawText(await paintDefault(page));
    expect.soft(header).toContain('watchlist.page.sort.marketCap');
    expect.soft(header).toContain('watchlist.page.sort.pe');
    expect.soft(cards.match(/watchlist\.page\.sort\.marketCap75000/g) ?? []).toHaveLength(3);
    expect.soft(cards.match(/watchlist\.page\.peFy15x/g) ?? []).toHaveLength(3);
  });

  it.each(['price', 'pe', 'marketCap'])('con datos ya resueltos, conserva solo el criterio %s entre columnas vacías', async (sort) => {
    m.state.mockResolvedValue({ items: ['AAA', 'BBB', 'CCC'].map(item), unavailable: false });
    m.entry.mockImplementation(async (symbol: string) => full(symbol, 75, { marketCap: null, peRatio: null }));
    const { default: Page } = await import('@/app/(root)/watchlist/page');
    const page = await Page({ searchParams: Promise.resolve({ sort }) });
    const header = rawText(find(page, TableHeader));
    expect(header.includes('watchlist.page.sort.marketCap')).toBe(sort === 'marketCap');
    expect(header.includes('watchlist.page.sort.pe')).toBe(sort === 'pe');
  });

  it('la cabecera de escritorio y las etiquetas de tarjeta incluyen 1M, 1A y 52 semanas', async () => {
    m.state.mockResolvedValue({ items: [item('AAA')], unavailable: false });
    m.entry.mockImplementation(async (symbol: string) => full(symbol, 75));
    m.monitor.mockResolvedValue({ items: { AAA: PERF_ITEM }, earningsStatus: 'stored' });
    const { default: Page } = await import('@/app/(root)/watchlist/page');
    const tree = await Page({ searchParams: Promise.resolve({}) });
    // Cabecera de escritorio: enlaces ordenables de las tres columnas.
    const header = rawText(tree);
    for (const key of [
      'watchlist.page.sort.ret1m',
      'watchlist.page.sort.ret1y',
      'watchlist.page.sort.range52w',
    ]) {
      expect(header).toContain(key);
    }
    // Tarjeta (mismo árbol, etiquetas xl:hidden): cada métrica se nombra.
    const card = rawText(await paintDefault(tree));
    for (const key of [
      'watchlist.page.ret1mLabel',
      'watchlist.page.ret1yLabel',
      'watchlist.page.range52wLabel',
    ]) {
      expect(card).toContain(key);
    }
  });

  it('pinta 12 de 60 filas sin esperar FX ni cobertura y reutiliza un único contexto de cambio', async () => {
    const symbols = Array.from({ length: 60 }, (_, i) => `T${String(i + 1).padStart(2, '0')}`);
    m.state.mockResolvedValue({ items: symbols.map(item), unavailable: false });
    m.coverage.mockReturnValue(new Promise(() => {}));
    let resolveFx!: (context: unknown) => void;
    m.fx.mockReturnValue(new Promise(resolve => { resolveFx = resolve; }));
    const { default: Page } = await import('@/app/(root)/watchlist/page');
    const page = await Promise.race([
      Page({ searchParams: Promise.resolve({ page: '2', sort: 'symbol', dir: 'asc' }) }),
      new Promise(resolve => setTimeout(() => resolve('bloqueada'), 2000)),
    ]);
    expect(order(page)).toEqual(symbols.slice(12, 24));
    expect(m.basics).toHaveBeenCalledWith(symbols.slice(12, 24));
    expect(m.entry).toHaveBeenCalledTimes(12);
    // Filas y resumen comparten el mismo monitor de la lista completa.
    // Las cotizaciones de arriba se limitan a la página visible.
    expect(m.monitor).toHaveBeenCalledExactlyOnceWith(symbols);
    expect(m.fx).toHaveBeenCalledTimes(1);
    expect(m.coverage).toHaveBeenCalledTimes(1);
    const fxRates = [{ currency: 'USD', rate: 0.9 }];
    resolveFx({ fxRates, baseCurrency: 'EUR' });
    const streams = find(await paintDefault(page), 'AnalystTargetStream');
    expect(streams).toHaveLength(12);
    const target = await (streams[0].type as (p: unknown) => Promise<El>)(streams[0].props);
    expect(target.props).toMatchObject({ symbol: 'T13', referencePrice: 100, fxRates, baseCurrency: 'EUR' });
  });

  it.each([
    { coverage: null, unavailable: true },
    { coverage: { followed: 1, evaluated: 1, covered: 1, coverage_pct: 100 }, unavailable: true },
  ])('expone un fallo de cobertura con reintento sin bloquear la lista: %j', async (result) => {
    m.state.mockResolvedValue({ items: [item('AAA')], unavailable: false });
    m.coverage.mockResolvedValue(result);
    const { default: Page } = await import('@/app/(root)/watchlist/page');
    const page = await Page({ searchParams: Promise.resolve({ sort: 'symbol' }) });
    const [stream] = find(page, 'ThesisCoverageStream');
    const out = await (stream.type as (p: unknown) => Promise<unknown>)(stream.props);
    expect(rawText(out)).toContain('watchlist.page.slotUnavailable');
    expect(rawText(out)).not.toContain('watchlist.page.thesisCoverage:');
    const [retry] = find(out, 'ResearchRetryButton');
    expect(retry.props?.label).toBe('watchlist.page.slotRetry');
    expect(retry.props?.className).toContain('min-h-11');
    expect(m.coverage).toHaveBeenCalledTimes(1);
  });

  it('si todo el análisis está pausado no deja un hueco ni publica una ratio 0/0', async () => {
    m.state.mockResolvedValue({ items: [item('AAA')], unavailable: false });
    m.coverage.mockResolvedValue({
      coverage: { followed: 1, paused: 1, evaluated: 0, covered: 0, generating: 0, coverage_pct: 0 }, unavailable: false,
    });
    const { default: Page } = await import('@/app/(root)/watchlist/page');
    const page = await Page({ searchParams: Promise.resolve({}) });
    const [stream] = find(page, 'ThesisCoverageStream');
    const out = await (stream.type as (p: unknown) => Promise<unknown>)(stream.props);
    expect(rawText(out)).toContain('watchlist.page.thesisCoveragePaused');
    expect(rawText(out)).not.toContain('watchlist.page.thesisCoverage:');
    expect(find(out, 'ResearchRetryButton')).toHaveLength(0);
  });

  it('keeps the active thesis coverage denominator separate from the whole watchlist', async () => {
    m.state.mockResolvedValue({ items: [item('AAA'), item('BBB'), item('CCC')], unavailable: false });
    m.coverage.mockResolvedValue({ coverage: { covered: 1, evaluated: 2, followed: 3, paused: 1, coverage_pct: 50, generating: 0 }, unavailable: false });
    const { default: Page } = await import('@/app/(root)/watchlist/page');
    const tree = await Page({ searchParams: Promise.resolve({}) });
    const [stream] = find(tree, 'ThesisCoverageStream');
    const text = rawText(await (stream.type as (p: unknown) => Promise<unknown>)(stream.props));
    expect(text).toContain('watchlist.page.thesisCoverage:{"covered":1,"evaluated":2,"pct":"50"}');
    expect(text).toContain('watchlist.page.thesisCoverageTotal:{"total":3}');
  });

  it('pinta rentabilidad 1M/1A y distancia al máximo/mínimo de 52 semanas', async () => {
    m.state.mockResolvedValue({ items: [item('AAA')], unavailable: false });
    m.entry.mockImplementation(async (symbol: string) => full(symbol, 75));
    m.monitor.mockResolvedValue({ items: { AAA: PERF_ITEM }, earningsStatus: 'stored' });
    const { default: Page } = await import('@/app/(root)/watchlist/page');
    const tree = await Page({ searchParams: Promise.resolve({}) });
    const painted = await paintDefault(tree);

    const ret1m = byTestId(painted, 'watchlist-ret-1m');
    const ret1y = byTestId(painted, 'watchlist-ret-1y');
    const range = byTestId(painted, 'watchlist-range-52w');
    expect(ret1m).toHaveLength(1);
    expect(ret1y).toHaveLength(1);
    expect(range).toHaveLength(1);
    expect(rawText(ret1m[0])).toContain('pct(10)');
    expect(rawText(ret1y[0])).toContain('pct(-5)');
    // 75 frente a máximo 100 = -25 %; frente a mínimo 50 = +50 %.
    expect(rawText(range[0])).toContain('pct(-25)');
    expect(rawText(range[0])).toContain('pct(50)');
    expect(range[0].props?.title).toContain('$100');
    expect(range[0].props?.title).toContain('$50');
    expect(range[0].props?.title).toContain('fecha(2026-11-01)');
  });

  it.each([{ low_52w_sessions: 120 }, { change_1y_pct: null }])('sin cobertura anual demostrada no publica el rango (%o)', async (missing) => {
    m.state.mockResolvedValue({ items: [item('AAA')], unavailable: false });
    m.entry.mockImplementation(async (symbol: string) => full(symbol, 75));
    m.monitor.mockResolvedValue({ items: { AAA: { ...PERF_ITEM, ...missing } }, earningsStatus: 'stored' });
    const { default: Page } = await import('@/app/(root)/watchlist/page');
    const painted = await paintDefault(await Page({ searchParams: Promise.resolve({}) }));
    const [range] = byTestId(painted, 'watchlist-range-52w');
    expect(range.props?.title).toContain('range52wShortSessions');
    expect(rawText(range)).not.toContain('pct(');
    expect(rawText(painted)).not.toMatch(/watchlist\.page\.low52(?:\s|$)/);
  });

  it.each([[50.5, true], [55, false]] as const)('only displays the low badge within 2% of the converted GBX low (%s)', async (price, expected) => {
    m.state.mockResolvedValue({ items: [item('AAA')], unavailable: false });
    m.entry.mockImplementation(async (symbol: string) => full(symbol, price, { currency: 'GBP' }));
    m.monitor.mockResolvedValue({ items: { AAA: { ...PERF_ITEM, low_52w: 5000, high_52w: 10000, currency: 'GBX' } }, earningsStatus: 'stored' });
    const { default: Page } = await import('@/app/(root)/watchlist/page');
    const painted = await paintDefault(await Page({ searchParams: Promise.resolve({}) }));
    expect(rawText(painted).includes('watchlist.page.low52')).toBe(expected);
  });

  it('sin serie de 1M/1A/52s deja N/D en la celda y el motivo en el title', async () => {
    m.state.mockResolvedValue({ items: [item('AAA')], unavailable: false });
    m.entry.mockImplementation(async (symbol: string) => full(symbol, 75));
    m.monitor.mockResolvedValue({ items: {}, earningsStatus: 'stored' });
    const { default: Page } = await import('@/app/(root)/watchlist/page');
    const tree = await Page({ searchParams: Promise.resolve({}) });
    const painted = await paintDefault(tree);
    const ret1m = byTestId(painted, 'watchlist-ret-1m');
    const spans = find(ret1m[0], 'span');
    expect(rawText(spans.filter((s) => s.props?.['aria-hidden'] === 'true'))).toBe('—');
    expect(rawText(spans.filter((s) => s.props?.className === 'sr-only'))).toBe('N/D: watchlist.page.retNoData');
    expect(rawText(ret1m[0])).not.toContain('watchlist.page.ret1mTitle');
    expect(ret1m[0].props?.title).toBe('watchlist.page.retNoData');
  });

  it('ordena por 1M y deja los N/D al final en ambas direcciones', async () => {
    m.state.mockResolvedValue({ items: ['A', 'B', 'ND'].map(item), unavailable: false });
    m.entry.mockImplementation(async (symbol: string) => full(symbol, 10));
    m.monitor.mockResolvedValue({
      items: {
        A: { ...PERF_ITEM, change_1m_pct: 10 },
        B: { ...PERF_ITEM, change_1m_pct: 20 },
        ND: { ...PERF_ITEM, change_1m_pct: null },
      },
      earningsStatus: 'stored',
    });
    const { default: Page } = await import('@/app/(root)/watchlist/page');
    const desc = await Page({ searchParams: Promise.resolve({ sort: 'ret1m', dir: 'desc' }) });
    expect(order(desc)).toEqual(['B', 'A', 'ND']);
    const asc = await Page({ searchParams: Promise.resolve({ sort: 'ret1m', dir: 'asc' }) });
    expect(order(asc)).toEqual(['A', 'B', 'ND']);
  });

  it('cada fila ofrece «Crear alerta» con el flujo existente', async () => {
    m.state.mockResolvedValue({ items: [item('AAA'), item('BBB')], unavailable: false });
    m.entry.mockImplementation(async (symbol: string) => full(symbol, 75));
    const { default: Page } = await import('@/app/(root)/watchlist/page');
    const tree = await Page({ searchParams: Promise.resolve({}) });
    const alerts = find(tree, 'QuickAlertButton');
    // Una instancia por empresa (no una por vista): el popover se monta una vez.
    expect(alerts.map((a) => a.props?.ticker).sort()).toEqual(['AAA', 'BBB']);
    expect(alerts.every((a) => a.props?.compact === true)).toBe(true);
    const options = find(tree, 'summary').filter((part) => String(part.props?.['aria-label']).includes('optionsOf'));
    expect(options).toHaveLength(2);
    expect(options.every((part) => String(part.props?.className).includes('min-h-11'))).toBe(true);
    const removals = find(tree, 'WatchlistRemoveButton');
    expect(removals).toHaveLength(2);
    expect(removals.every((part) => part.props?.variant === 'menu-item')).toBe(true);
  });
});
