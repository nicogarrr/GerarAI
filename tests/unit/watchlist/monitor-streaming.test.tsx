import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

// /watchlist no debe esperar a getDcaSignals (7,9 s medidos en prod por
// rendimiento movil, 2026-11-14) para devolver el documento: el panel DCA y
// los badges de fila llegan por streaming dentro de su <Suspense> (cambio
// autorizado por Nico: logica, datos y componentes DCA intactos, solo cambia
// DONDE se espera la promesa).
const m = vi.hoisted(() => ({
  dated: vi.fn(),
  dca: vi.fn(),
  monitor: vi.fn(),
  basics: vi.fn(),
  single: vi.fn(),
  entry: vi.fn(),
  state: vi.fn(),
}));
vi.mock('@/lib/actions/watchlist-new-13f.actions',()=>({getWatchlistNew13f:async()=>({items:[],unavailable:false})}));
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
  getResearchCompanyBasics: m.single,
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

// Import/transform time is not page data latency. Load the module before
// the streaming assertion's clock starts (cold VM imports can exceed 1s).
let WatchlistPage: typeof import('@/app/(root)/watchlist/page')['default'];
beforeAll(async () => {
  ({ default: WatchlistPage } = await import('@/app/(root)/watchlist/page'));
});

async function renderPage() {
  return WatchlistPage({ searchParams: Promise.resolve({}) });
}


beforeEach(() => {
  vi.clearAllMocks();
  m.state.mockResolvedValue({ items: [{ symbol: 'AAPL', addedAt: new Date(0), analysis: null }], unavailable: false });
  m.single.mockResolvedValue(null);
  m.basics.mockResolvedValue({ AAPL: { name: 'Apple', exchange: 'NASDAQ', currency: 'USD' } });
  m.entry.mockImplementation(async (symbol: string) => ({ symbol, name: 'Apple', exchange: 'NASDAQ', currency: 'USD', price: 100, change: 1, changePercent: 1, marketCap: 1, peRatio: 10, priceKind: 'live', priceAsOf: null, quoteSymbol: null }));
  m.dated.mockResolvedValue({});
  m.dca.mockResolvedValue({ data: null, unavailable: false });
  m.monitor.mockResolvedValue({ items: {}, earningsStatus: 'ok' });
});

describe('monitor latency is not document latency',()=>{
 it('returns header and initial rows while monitor remains unresolved',async()=>{
  m.monitor.mockReturnValue(new Promise(()=>{}));
  const started=performance.now();
  const result=await Promise.race([renderPage(),new Promise(resolve=>setTimeout(()=>resolve('blocked'),2500))]);
  console.log('SIMULATED monitor=pending document_ms='+Math.round(performance.now()-started));
  expect(result).not.toBe('blocked');
  expect(find(result,'MonitorStockStream').length).toBeGreaterThan(0);
 });
 it('streams actual summary, rank, low52 and earnings once monitor resolves',async()=>{
  m.basics.mockResolvedValue({ AAPL: { name:'Apple',currency:'USD' } });
  m.monitor.mockResolvedValue({ items:{ AAPL:{ low_52w:100,high_52w:120,low_52w_sessions:230,change_1y_pct:0,currency:'USD',next_earnings_date:'2026-12-01',next_earnings_source:'NASDAQ', fair_value:120,fair_value_publishable:true,fair_value_ratio:1.2,valuation_rank:{quintile:1,cheaper_than_pct:90,peers:40},fair_value_source:'tesis' } },earningsStatus:'ok' });
  const page=await renderPage();
  const rows=find(page,'EntryRowStream');
  const row=await (rows[0].type as (props: unknown) => Promise<unknown>)(rows[0].props);
  const dated=find(row,'DatedRow');
  const painted=await (dated[0].type as (props: unknown) => Promise<unknown>)(dated[0].props);
  const pieces=[...find(page,'MonitorStockStream').slice(0,1),...find(painted,'MonitorStockStream')];
  const resolved=await Promise.all(pieces.map(el=>(el.type as (props: unknown) => Promise<unknown>)(el.props)));
  const json=JSON.stringify(resolved);
  expect(json).toContain('watchlist.page.fairValue.summary');
  expect(json).toContain('watchlist.page.low52');
  expect(json).toContain('2026-12-01');
  expect(json).toContain('NASDAQ');

 });
 it('still waits for monitor when user sorts earnings',async()=>{
  let release!: (value: unknown)=>void;
  m.monitor.mockReturnValue(new Promise(resolve=>{release=resolve}));
  let returned=false;
  const pending=WatchlistPage({searchParams:Promise.resolve({sort:'earnings'})}).then(value=>{returned=true;return value});
  await new Promise(resolve=>setTimeout(resolve,20));
  expect(returned).toBe(false);
  release({items:{},earningsStatus:'stored'});
  const page=await pending;
  expect(find(page,'MonitorStockStream')).toHaveLength(0);
 });
});

describe('una sola lectura del monitor por carga', () => {
  const items = (count: number) => ({
    items: Array.from({ length: count }, (_, i) => ({ symbol: `S${i}`, addedAt: new Date(0), analysis: null })),
    unavailable: false,
  });

  it('con más símbolos que la página visible pide la lista entera una vez y la reutiliza', async () => {
    m.state.mockResolvedValue(items(13));
    m.basics.mockResolvedValue({});
    await renderPage();
    expect(m.monitor).toHaveBeenCalledTimes(1);
    expect(m.monitor.mock.calls[0][0]).toHaveLength(13);
  });

  it('con 61 símbolos, página y resumen comparten la única lectura lógica de la lista completa', async () => {
    const list = items(61);
    m.state.mockResolvedValue(list);
    m.basics.mockResolvedValue({});
    await renderPage();
    // getWatchlistMonitor reparte el lote antes de llamar al backend.
    expect(m.monitor.mock.calls.map(([symbols]) => symbols)).toEqual([list.items.map(({ symbol }) => symbol)]);
  });
});

describe('primer enlace de Seguimiento', () => {
  beforeEach(() => { vi.useFakeTimers(); });
  afterEach(() => { vi.useRealTimers(); });

  const visible = (el: unknown): string => {
    if (typeof el === 'string') return el;
    if (Array.isArray(el)) return el.map(visible).join(' ');
    const props = (el as El | undefined)?.props;
    return props ? [props.href, visible(props.children), visible(props.fallback)].join(' ') : '';
  };
  const resolveStream = (el: El) => (el.type as (props: unknown) => Promise<unknown>)(el.props);

  it.each(['added', 'symbol'])('permite abrir la ficha por %s sin esperar al lote ni inventar precios', async sort => {
    const batch = Promise.withResolvers<unknown>();
    m.basics.mockReturnValue(batch.promise);
    const page = WatchlistPage({ searchParams: Promise.resolve({ sort }) });
    await vi.advanceTimersByTimeAsync(150);
    const shell = await Promise.race([page, Promise.resolve(null)]);
    const [row] = find(shell, 'WatchlistEntry');
    expect(visible(row)).toContain('/research/AAPL');
    expect(visible(row)).toContain('common.states.loading');
    expect(visible(row)).not.toContain('watchlist.page.noData');
    expect(find(row, 'WatchlistBuyAction')).toHaveLength(0);
    // La entrada ya arrancó (las métricas del backend no esperan al master),
    // pero recibe la PROMESA del master: la cotización sigue sin poder salir
    // antes de conocer el listado real.
    expect(m.entry).toHaveBeenCalledTimes(1);
    expect(m.entry.mock.calls[0][0]).toBe('AAPL');
    expect(await Promise.race([m.entry.mock.calls[0][1], Promise.resolve('pending')])).toBe('pending');
    expect(m.single).not.toHaveBeenCalled();

    // Un lote más lento que los 3 s de la fila no consume su presupuesto.
    await vi.advanceTimersByTimeAsync(3100);
    const master = { name: 'Apple', currency: 'USD', exchange: 'NASDAQ' };
    batch.resolve({ AAPL: master });
    const details = await resolveStream(find(shell, 'BasicsRowStream')[0]);
    const quoted = await resolveStream(find(details, 'EntryRowStream')[0]);
    expect(m.entry).toHaveBeenCalledTimes(1);
    expect(await m.entry.mock.calls[0][1]).toEqual(master);
    expect(visible(quoted)).toContain('$100');
    expect(m.basics).toHaveBeenCalledTimes(1);
    expect(m.single).not.toHaveBeenCalled();
  });

  it('una lectura individual lenta no retiene las demás ni cambia su divisa', async () => {
    const slow = Promise.withResolvers<unknown>();
    const master = { name: 'Empresa parisina', currency: 'EUR', exchange: 'XPAR' };
    m.state.mockResolvedValue({ items: ['SLOW', 'FAST'].map(symbol => ({ symbol, addedAt: new Date(0), analysis: null })), unavailable: false });
    m.basics.mockResolvedValue(null);
    m.single.mockImplementation(async (symbol: string) => symbol === 'SLOW' ? slow.promise : master);
    m.entry.mockResolvedValue(null);
    const page = renderPage();
    await vi.advanceTimersByTimeAsync(150);
    const shell = await Promise.race([page, Promise.resolve(null)]);
    const rows = find(shell, 'BasicsRowStream');
    expect(rows).toHaveLength(2);
    const fast = await resolveStream(rows[1]);
    expect(visible(fast)).toContain(master.name);
    const fastCall = m.entry.mock.calls.find((call: unknown[]) => call[0] === 'FAST');
    expect(fastCall).toBeDefined();
    expect(await fastCall?.[1]).toEqual(master);
    slow.resolve(null);
    await resolveStream(rows[0]);
    const [summary] = find(shell, 'StocksStream');
    const stocks = await summary.props?.promise;
    expect(stocks).toMatchObject([{ symbol: 'SLOW' }, { symbol: 'FAST', currency: 'EUR', price: null }]);
    expect(m.single).toHaveBeenCalledTimes(2);
  });

  it('una ordenación por métrica sigue esperando al maestro', async () => {
    const batch = Promise.withResolvers<unknown>();
    m.basics.mockReturnValue(batch.promise);
    const page = WatchlistPage({ searchParams: Promise.resolve({ sort: 'price' }) });
    await vi.advanceTimersByTimeAsync(150);
    expect(await Promise.race([page, Promise.resolve(null)])).toBeNull();
    batch.resolve({ AAPL: { name: 'Apple', currency: 'USD' } });
    const result = await page;
    expect(find(result, 'BasicsRowStream')).toHaveLength(0);
    expect(find(result, 'WatchlistEntry')).toHaveLength(1);
  });
});


describe('el monitor lento no borra datos ni bloquea ordenaciones independientes', () => {
  const renderedText = (node: unknown): string => {
    if (typeof node === 'string') return node;
    if (Array.isArray(node)) return node.map(renderedText).join(' ');
    const props = (node as El | undefined)?.props;
    return props ? [renderedText(props.title), renderedText(props.children)].join(' ') : '';
  };
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it('con rendimientos, usa un monitor válido que responde después del presupuesto de fila', async () => {
    const slow = Promise.withResolvers<unknown>();
    m.monitor.mockReturnValue(slow.promise);
    let returned = false;
    const page = WatchlistPage({ searchParams: Promise.resolve({ sort: 'ret1m' }) }).then(result => {
      returned = true;
      return result;
    });
    await vi.advanceTimersByTimeAsync(4500);
    expect(returned).toBe(false);
    slow.resolve({
      items: { AAPL: { change_1m_pct: 7, next_earnings_date: '2026-12-28', next_earnings_source: 'NASDAQ' } },
      earningsStatus: 'stored', unavailable: false,
    });
    const rendered = renderedText(await page);
    expect(rendered).toContain('2026-12-28');
    expect(rendered).not.toContain('watchlist.page.overview.unavailable');
  });

  it('con precio, no bloquea el documento y sigue leyendo el monitor por streaming', async () => {
    const slow = Promise.withResolvers<unknown>();
    m.monitor.mockReturnValue(slow.promise);
    let returned = false;
    const page = WatchlistPage({ searchParams: Promise.resolve({ sort: 'price' }) }).then(result => {
      returned = true;
      return result;
    });
    await vi.advanceTimersByTimeAsync(150);
    expect(returned).toBe(true);
    const shell = await page;
    const streams = find(shell, 'MonitorStockStream');
    expect(streams.length).toBeGreaterThan(0);
    slow.resolve({ items: {}, earningsStatus: 'stored', unavailable: false });
    expect(m.monitor).toHaveBeenCalledTimes(1);
  });

  it('declares monitor unavailable only after the actual monitor wait expires', async () => {
    m.monitor.mockReturnValue(new Promise(() => {}));
    let returned = false;
    const page = WatchlistPage({ searchParams: Promise.resolve({ sort: 'earnings' }) }).then(result => {
      returned = true;
      return result;
    });
    await vi.advanceTimersByTimeAsync(7499);
    expect(returned).toBe(false);
    await vi.advanceTimersByTimeAsync(1);
    const rendered = renderedText(await page);
    expect(rendered).toContain('watchlist.page.overview.unavailable');
    expect(rendered).toContain('watchlist.page.earningsUnavailable');
  });

  it('con ret1m y el monitor vencido: N/D temporal declarado, sin orden ficticio ni «sin datos» de verdad (IAW-03)', async () => {
    m.monitor.mockReturnValue(new Promise(() => {}));
    let returned = false;
    const page = WatchlistPage({ searchParams: Promise.resolve({ sort: 'ret1m' }) }).then(result => {
      returned = true;
      return result;
    });
    await vi.advanceTimersByTimeAsync(7499);
    expect(returned).toBe(false);
    await vi.advanceTimersByTimeAsync(1);
    const rendered = renderedText(await page);
    // Las celdas de rendimiento declaran el N/D temporal del monitor...
    expect(rendered).toContain('watchlist.page.monitorCellUnavailable');
    // ...la tabla declara que no se pudo ordenar por la métrica...
    expect(rendered).toContain('watchlist.page.sortMonitorUnavailable');
    // ...y ningún motivo afirma una ausencia de datos que no se llegó a leer.
    expect(rendered).not.toContain('watchlist.page.retNoData');
    expect(rendered).not.toContain('watchlist.page.range52wNoData');
  });
});
