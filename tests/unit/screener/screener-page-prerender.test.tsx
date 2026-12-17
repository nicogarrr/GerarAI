import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import type { ComponentProps } from 'react';
import { prerender } from 'react-dom/static';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Prerender de app/(root)/screener/page.tsx: el archivo estaba al 14% de
// líneas y 0% de ramas (auditoría 29-nov-2026, puerta >=85/85 por archivo).
// Fixtures espejo de tests/unit/actions/screener.actions.test.ts (baseRow) y
// de los shapes reales de las acciones mockeadas. El régimen se mockea a
// nivel de componente: sus ramas viven en components/market/MarketRegime.tsx.
const mocks = vi.hoisted(() => ({
  locale: 'es',
  getScreenerStocksRealWithStatus: vi.fn(),
  getSavedScreenerEngines: vi.fn(),
  getMarketIndicesResult: vi.fn(),
  getMarketMoversResult: vi.fn(),
  getTickerContext: vi.fn(),
  getWatchlistState: vi.fn(),
  observeFollow: vi.fn<(props: ComponentProps<typeof import('@/components/screener/FollowButton').default>) => void>(),
  refresh: vi.fn(),
  replace: vi.fn(),
}));

vi.mock('next/headers', () => ({
  cookies: async () => ({ get: () => ({ value: mocks.locale }) }),
  headers: async () => new Headers(),
}));
vi.mock('next/navigation', () => ({
  useRouter: () => ({ refresh: mocks.refresh, replace: mocks.replace }),
  usePathname: () => '/screener', // ScreenerTabs (#7304) lee usePathname: sin el, el mock falla
}));
vi.mock('@/lib/actions/screener.actions', () => ({
  getScreenerStocksRealWithStatus: mocks.getScreenerStocksRealWithStatus,
  getSavedScreenerEngines: mocks.getSavedScreenerEngines,
}));
vi.mock('@/lib/actions/market.actions', () => ({
  getMarketIndicesResult: mocks.getMarketIndicesResult,
  getMarketMoversResult: mocks.getMarketMoversResult,
}));
vi.mock('@/lib/actions/ticker-context.actions', () => ({ getTickerContext: mocks.getTickerContext }));
vi.mock('@/lib/actions/watchlist.actions', () => ({
  getWatchlistState: mocks.getWatchlistState,
  addToWatchlist: vi.fn(),
  removeFromWatchlist: vi.fn(),
}));
vi.mock('@/components/screener/FollowButton', async (importOriginal) => {
  const { default: FollowButton } = await importOriginal<typeof import('@/components/screener/FollowButton')>();
  return { default: (props: ComponentProps<typeof FollowButton>) => {
    mocks.observeFollow(props);
    return <FollowButton {...props} />;
  } };
});
vi.mock('@/components/market/MarketRegime', () => ({
  MarketRegimeVista: () => <div data-testid="market-regime-stub" />,
}));

import ScreenerPage from '@/app/(root)/screener/page';
import { AppError } from '@/lib/types/errors';
import { LocaleProvider } from '@/lib/i18n/client';

// Misma forma que baseRow de tests/unit/actions/screener.actions.test.ts.
const rowOf = (symbol: string, over: Record<string, unknown> = {}) => ({
  symbol,
  name: `${symbol} Inc`,
  price: 999,
  change: 0,
  changePercent: 0,
  marketCap: 1,
  volume: 1,
  prevClose: 998,
  sector: 'Information Technology',
  exchange: 'NASDAQ',
  type: 'Stock',
  pe: null,
  pb: null,
  roe: null,
  beta: null,
  ...over,
});

const screenerOk = (rows: unknown[], over: Record<string, unknown> = {}) => ({
  rows,
  refreshing: false,
  unavailable: false,
  universeSize: 1200,
  ...over,
});

const indexOf = (symbol: string, unit: 'index' | 'usd') => ({
  symbol,
  name: symbol,
  price: 5000,
  change: 10,
  changePercent: 0.2,
  priceAsOf: 1762905600,
  unit,
});

async function renderHtml(search: Record<string, string> = {}, withLocaleProvider = false) {
  const page = await ScreenerPage({ searchParams: Promise.resolve(search) });
  const { prelude } = await prerender(withLocaleProvider ? <LocaleProvider locale={mocks.locale === 'en' ? 'en' : 'es'}>{page}</LocaleProvider> : page);
  return new Response(prelude).text();
}

beforeEach(() => {
  mocks.locale = 'es';
  for (const key of ['getScreenerStocksRealWithStatus', 'getSavedScreenerEngines', 'getMarketIndicesResult', 'getMarketMoversResult', 'getTickerContext', 'getWatchlistState', 'refresh', 'replace'] as const) {
    mocks[key].mockReset();
  }
  mocks.getSavedScreenerEngines.mockResolvedValue([]);
  mocks.getMarketIndicesResult.mockResolvedValue({ data: [], error: null });
  mocks.getTickerContext.mockResolvedValue({ portfolioTickers: [], watchlistTickers: [], availability: { portfolio: true, watchlist: true } });
  mocks.getWatchlistState.mockResolvedValue({ items: [], unavailable: false });
});

describe('/screener: prerender y cobertura de ramas', () => {
  it.each([
    { locale: 'es', wording: 'cuánto se han movido en la sesión indicada', stale: 'Mostrando la última lectura buena del 14 dic', misleading: 'cuánto se ha movido hoy', expertDetail: 'Detalle para quien ya conoce el tema' },
    { locale: 'en', wording: 'how much they moved in the session shown', stale: 'Showing the last good read from Dec 14', misleading: 'how much they moved today', expertDetail: 'Detail for experienced readers' },
  ])('distingue la sesión del snapshot y no dice hoy con una lectura antigua ($locale)', async ({ locale, wording, stale, misleading, expertDetail }) => {
    mocks.locale = locale;
    mocks.getScreenerStocksRealWithStatus.mockResolvedValueOnce(screenerOk(
      [rowOf('AAPL', { currency: 'USD', changePercent: 1.25, priceDate: '2026-12-14' })],
      { staleAsOf: '2026-12-14T10:00:00Z' },
    ));
    const html = await renderHtml();
    expect(html).toContain(stale);
    expect(html).not.toContain(misleading);
    // El resumen llano ya no va como bloque antes de la primera fila:
    // vive en la (i) del título (InfoTip), cuyo popover cerrado no se
    // prerenderiza. En el HTML consta el disparador de la (i) y la
    // redacción se verifica en el diccionario que la (i) pinta al abrir.
    expect(html).toContain(expertDetail);
    const messages = JSON.parse(readFileSync(join(process.cwd(), `lib/i18n/messages/${locale}/screener.json`), 'utf8'));
    expect(messages.plainSummary).toContain(wording);
    expect(messages.plainSummary).not.toContain(misleading);
  });

  it('comparte la identidad de una lectura de watchlist entre sus filas y la renueva en cada lectura válida', async () => {
    mocks.getScreenerStocksRealWithStatus.mockResolvedValue(screenerOk([rowOf('AAPL'), rowOf('MSFT')]));
    const read = async () => {
      mocks.observeFollow.mockClear();
      await renderHtml({});
      return mocks.observeFollow.mock.calls.map(([props]) => props);
    };
    const first = await read();
    const second = await read();
    expect(first.map(({ symbol }) => symbol).sort()).toEqual(['AAPL', 'MSFT']);
    expect(first.every(({ membershipSnapshot, isFollowed }) =>
      typeof membershipSnapshot === 'string' && membershipSnapshot === first[0]?.membershipSnapshot && !isFollowed,
    )).toBe(true);
    expect(second.every(({ membershipSnapshot }) => membershipSnapshot === second[0]?.membershipSnapshot)).toBe(true);
    expect(second[0]?.membershipSnapshot).not.toBe(first[0]?.membershipSnapshot);
    mocks.getWatchlistState.mockResolvedValue({ items: [], unavailable: true });
    const unavailable = await read();
    expect(unavailable).toHaveLength(2);
    expect(unavailable.every(({ membershipSnapshot, stateUnknown }) => stateUnknown && membershipSnapshot === undefined)).toBe(true);
  });

  it.each([
    { locale: 'es', label: 'Reintentar', dir: 'desc' },
    { locale: 'en', label: 'Retry', dir: 'asc' },
  ])('reintentar conserva sector y orden durante un fallo y una carga fría ($locale)', async ({ locale, label, dir }) => {
    mocks.locale = locale;
    const search = { sector: 'Health Care', orden: 'cambio', dir };
    const error = new AppError('sin red', 'EXTERNAL_API_ERROR', 503);
    mocks.getScreenerStocksRealWithStatus.mockRejectedValueOnce(error)
      .mockResolvedValueOnce(screenerOk([], { refreshing: true, universeSize: null }));
    mocks.getMarketIndicesResult.mockResolvedValueOnce({ data: [], error });
    for (const count of [2, 1]) {
      const doc = new DOMParser().parseFromString(await renderHtml(search), 'text/html');
      const retry = Array.from(doc.querySelectorAll('a')).filter(link => link.textContent?.trim() === label);
      expect(retry).toHaveLength(count);
      for (const link of retry) {
        const url = new URL(link.getAttribute('href')!, 'https://example.test');
        expect(url.pathname).toBe('/screener');
        expect(Object.fromEntries(url.searchParams)).toEqual(search);
      }
    }
  });

  it('el reintento no propaga un orden inválido ni parámetros ajenos a la vista', async () => {
    mocks.getScreenerStocksRealWithStatus.mockResolvedValueOnce(screenerOk([], { unavailable: true }));
    const doc = new DOMParser().parseFromString(await renderHtml({
      sector: 'Energy', orden: 'otra', dir: 'asc', pagina: '9',
    }), 'text/html');
    const retry = Array.from(doc.querySelectorAll('a')).find(link => link.textContent?.trim() === 'Reintentar');
    expect(retry?.getAttribute('href')).toBe('/screener?sector=Energy');
    expect(doc.querySelector('details.md\\:hidden')).toBeNull();
  });

  it.each([
    { locale: 'es', label: 'Cambio sesión', direction: 'Menor primero' },
    { locale: 'en', label: 'Session change', direction: 'Lowest first' },
  ])('las tarjetas y la tabla comparten el mismo orden y las mismas direcciones ($locale)', async ({ locale, label, direction }) => {
    mocks.locale = locale;
    mocks.getScreenerStocksRealWithStatus.mockResolvedValueOnce(screenerOk([
      rowOf('ACME', { changePercent: 1.75 }),
      rowOf('NODATA', { changePercent: null }),
      rowOf('BETA', { changePercent: -1.25 }),
    ]));
    const html = await renderHtml({ sector: 'Health Care', orden: 'cambio', dir: 'asc' });
    const doc = new DOMParser().parseFromString(html, 'text/html');
    const menu = doc.querySelector('details.md\\:hidden');
    expect(menu?.querySelector('summary')?.textContent).toContain(label);
    expect(menu?.querySelector('summary')?.textContent).toContain(direction);
    const hrefs = (selector: string) => Array.from(doc.querySelectorAll(selector), link => link.getAttribute('href'));
    expect(hrefs('details a[href*="orden="]')).toEqual(hrefs('thead a[href*="orden="]'));
    expect(hrefs('thead a[href*="orden="]')).toHaveLength(4);
    expect(menu?.querySelector('a[aria-current="true"]')?.getAttribute('href'))
      .toBe('/screener?sector=Health+Care&orden=cambio&dir=desc');
    expect(hrefs('tbody td[data-col="ticker"] a')).toEqual(['/research/BETA', '/research/ACME', '/research/NODATA']);
    expect(menu?.querySelector('a[href="/screener?sector=Health%20Care"]')).toBeTruthy();
  });

  it('vista empresas con filas: tabla con ticker, divisa válida y nula, variación nula, market cap nulo y fecha datada', async () => {
    mocks.getScreenerStocksRealWithStatus.mockResolvedValueOnce(screenerOk([
      rowOf('AAPL', { currency: 'USD', changePercent: 1.25, marketCap: 3e12, priceDate: '2026-11-27' }),
      rowOf('XYZ', { currency: null, changePercent: null, marketCap: null, priceDate: null, priceAsOf: 1762905600, priceTimestampKind: 'daily_candle_open' }),
    ]));
    mocks.getMarketIndicesResult.mockResolvedValueOnce({ data: [indexOf('^GSPC', 'index'), indexOf('BTC', 'usd')], error: null });
    mocks.getSavedScreenerEngines.mockResolvedValueOnce([{ id: 'e1', name: 'Calidad' }, { id: 'e2', name: 'Momentum' }]);
    mocks.getWatchlistState.mockResolvedValueOnce({ items: [{ symbol: 'AAPL', addedAt: new Date('2026-11-01') }], unavailable: false });
    const html = await renderHtml();
    expect(html).toContain('AAPL');
    expect(html).toContain('XYZ');
    expect(html).toContain('Calidad');
    expect(html).toContain('Momentum');
    // El denominador representa el universo global, no el sector seleccionado.
    expect(html).toContain('1.200 empresas en la selección básica');
  });

  it.each([
    ['es', 'Resultados visibles: 3 · 1.200 empresas en la selección básica', 'Finnhub (1/3)', 'Yahoo Finance (1/3)', 'Fuente no declarada (1/3)'],
    ['en', 'Visible results: 3 · 1,200 companies in the basic selection', 'Finnhub (1/3)', 'Yahoo Finance (1/3)', 'Source not declared (1/3)'],
  ])('declara universo global y el reparto de fuentes, no solo la moda (%s)', async (locale, coverage, ...sources) => {
    mocks.locale = locale;
    mocks.getScreenerStocksRealWithStatus.mockResolvedValueOnce(screenerOk([
      rowOf('ONE', { priceSource: 'finnhub' }),
      rowOf('TWO', { priceSource: 'yfinance' }),
      rowOf('THREE', { priceSource: 'unknown_internal' }),
    ]));
    const doc = new DOMParser().parseFromString(await renderHtml(), 'text/html');
    expect(doc.body.textContent).toContain(coverage);
    const summary = doc.querySelector('[data-testid="screener-quote-provenance"]');
    for (const source of sources) expect(summary?.textContent).toContain(source);
    expect(doc.body.textContent).not.toContain('unknown_internal');
  });

  it('muestra el resultado sin inventar el universo cuando falta y conserva una fuente unánime', async () => {
    mocks.getScreenerStocksRealWithStatus.mockResolvedValueOnce(screenerOk([
      rowOf('ONE', { priceSource: 'finnhub' }),
    ], { universeSize: null }));
    const doc = new DOMParser().parseFromString(await renderHtml(), 'text/html');
    expect(doc.body.textContent).toContain('Resultados del filtro: 1 · Cobertura: N/D');
    const summary = doc.querySelector('[data-testid="screener-quote-provenance"]');
    expect(summary?.textContent).toContain('Finnhub');
    expect(summary?.textContent).not.toContain('1/1');
  });

  it('lectura no disponible: muestra el alcance sin afirmar cero empresas ni fuente', async () => {
    mocks.getScreenerStocksRealWithStatus.mockResolvedValueOnce(screenerOk([], { unavailable: true, universeSize: null }));
    const doc = new DOMParser().parseFromString(await renderHtml(), 'text/html');
    expect(doc.body.textContent).toContain('Cobertura: N/D');
    expect(doc.body.textContent).toContain('Fuente no declarada');
    expect(doc.body.textContent).not.toContain('Resultados visibles: 0');
  });

  it.each([
    ['es', 'Fecha N/D', '2 precios sin fecha de sesión válida.'],
    ['en', 'Date N/A', '2 prices without a valid session date.'],
  ])('la fila y el resumen descartan fechas imposibles o futuras (%s)', async (locale, missing, summary) => {
    mocks.locale = locale;
    mocks.getScreenerStocksRealWithStatus.mockResolvedValueOnce(screenerOk([
      rowOf('INVALID', { priceDate: '2026-11-31', priceSource: 'yfinance' }),
      rowOf('FUTURE', { priceAsOf: Date.now() / 1000 + 60, priceTimestampKind: 'quote', priceSource: 'finnhub' }),
      rowOf('VALID', { priceDate: '2026-11-27', priceSource: 'finnhub' }),
    ]));
    const doc = new DOMParser().parseFromString(await renderHtml(), 'text/html');
    expect(doc.body.textContent).toContain(summary);
    for (const ticker of ['INVALID', 'FUTURE']) {
      const cell = doc.querySelector(`a[href="/research/${ticker}"]`)?.closest('tr')?.querySelector('[data-col="price"]');
      expect(cell?.textContent).toContain(missing);
      expect(cell?.textContent).not.toContain('2026');
    }
    expect(doc.querySelector('a[href="/research/VALID"]')?.closest('tr')?.querySelector('[data-col="price"]')?.textContent).not.toContain(missing);
  });

  it('variación: lo que se ve «0,00 %» va neutro; desde 0,01 % lleva tono estándar', async () => {
    mocks.getScreenerStocksRealWithStatus.mockResolvedValueOnce(screenerOk([
      rowOf('PLANO', { changePercent: 0.004 }),
      rowOf('SUBE', { changePercent: 0.005 }),
      rowOf('BAJA', { changePercent: -0.005 }),
      rowOf('NADA', { changePercent: null }),
    ]));
    const html = await renderHtml();
    const doc = new DOMParser().parseFromString(html, 'text/html');
    for (const [ticker, tone, expected] of [
      ['PLANO', 'text-gray-500', /^0,00\s*%$/],
      ['SUBE', 'text-good', /^\+0,01\s*%$/],
      ['BAJA', 'text-bad', /^-0,01\s*%$/],
      ['NADA', 'text-gray-500', /^N\/D$/],
    ] as const) {
      const row = doc.querySelector('tbody a[href="/research/' + ticker + '"]')?.closest('tr');
      const value = row?.querySelector('[data-col="change"] span:last-child');
      expect(value?.classList.contains(tone), ticker).toBe(true);
      expect(value?.textContent, ticker).toMatch(expected);
    }
  });

  it('backend caído (error propio): aviso ámbar en línea, índices unavailable y motor caído', async () => {
    mocks.getScreenerStocksRealWithStatus.mockRejectedValueOnce(new AppError('sin red', 'EXTERNAL_API_ERROR', 503));
    mocks.getMarketIndicesResult.mockResolvedValueOnce({ data: [], error: new AppError('sin red', 'EXTERNAL_API_ERROR', 503) });
    mocks.getSavedScreenerEngines.mockRejectedValueOnce(new AppError('sin red', 'EXTERNAL_API_ERROR', 503));
    const html = await renderHtml();
    expect(html).toContain('Reintentar');
    // La tarjeta de índices declara su propio fallo, no el del screener.
    expect(html).not.toContain('1.200');
  });

  it.each([
    ['es', 'Reintentar en 7 s', 'Reintentar'],
    ['en', 'Retry in 7 s', 'Retry'],
  ])('un 429 del screener bloquea el reintento sin ocultar la vista (%s)', async (locale, wait, retry) => {
    mocks.locale = locale;
    mocks.getScreenerStocksRealWithStatus.mockRejectedValueOnce(new AppError('Not for display', 'RESEARCH_API_ERROR', 429, { retryAfter: '7', retryAfterSeconds: 60 }));
    mocks.getMarketIndicesResult.mockResolvedValueOnce({ data: [], error: new AppError('Unavailable', 'RESEARCH_API_ERROR', 503) });
    const doc = new DOMParser().parseFromString(await renderHtml({ sector: 'Health Care', orden: 'cambio', dir: 'asc', q: 'MSFT' }, true), 'text/html');
    const control = Array.from(doc.querySelectorAll('button')).find(button => button.textContent?.trim() === wait);
    expect(control?.disabled).toBe(true);
    expect(Array.from(doc.querySelectorAll('a')).some(link => link.textContent?.trim() === retry)).toBe(false);
    expect(doc.body.textContent).not.toContain('Not for display');
    expect(doc.querySelector('input[name="sector"]')?.getAttribute('value')).toBe('Health Care');
  });

  it('un 429 con última lectura buena muestra la espera y conserva las filas fechadas', async () => {
    mocks.getScreenerStocksRealWithStatus.mockResolvedValueOnce(screenerOk([rowOf('MSFT')], { rateLimitSeconds: 7, staleAsOf: '2026-12-14T15:00:00Z' }));
    const html = await renderHtml();
    expect(html).toContain('Reintentar en 7 s');
    expect(html).toContain('href="/research/MSFT"');
    expect(html).toContain('Mostrando la última lectura buena');
  });

  it('carga fría (refreshing): lectura de precios cargando con reintento', async () => {
    mocks.getScreenerStocksRealWithStatus.mockResolvedValueOnce(screenerOk([], { refreshing: true, universeSize: null }));
    const html = await renderHtml();
    expect(html).toContain('Reintentar');
  });

  it('filtro sin resultados y sin refresh: lectura honesta sin reintento, índices vacíos y sin filtros guardados', async () => {
    mocks.getScreenerStocksRealWithStatus.mockResolvedValueOnce(screenerOk([], { universeSize: null }));
    const html = await renderHtml({ sector: 'Energy' });
    expect(html).not.toContain('Reintentar');
    expect(html).toContain('href="/screener?tab=filtros"');
  });

  it('sector desconocido cae al valor por defecto (Information Technology)', async () => {
    mocks.getScreenerStocksRealWithStatus.mockResolvedValueOnce(screenerOk([], { universeSize: null }));
    const html = await renderHtml({ sector: 'SectorInventado' });
    expect(mocks.getScreenerStocksRealWithStatus).toHaveBeenCalledWith({ sector: 'Information Technology', limit: 25 }, { rateLimitMode: 'surface' });
    expect(html).toContain('href="/screener?tab=filtros"');
  });

  it('vista bajadas: línea de sesión con un solo excluido (singular) y sin excluded_illiquid', async () => {
    mocks.getMarketMoversResult.mockResolvedValueOnce({
      data: {
        as_of: null,
        universe: 500,
        session_date: '2026-11-27',
        last_registered_at: null,
        excluded_not_comparable: 1,
        gainers: [],
        losers: [{ ticker: 'TSLA', name: 'Tesla', sector: 'Consumer Discretionary', currency: null, price: 240, change_pct: -2.4, volume: null, date: null }],
        most_active: [],
      },
      error: null,
    });
    const html = await renderHtml({ vista: 'bajadas' });
    expect(html).toContain('TSLA');
  });

  it('vista subidas: movers con sesión, excluidos y badges de contexto', async () => {
    mocks.getMarketMoversResult.mockResolvedValueOnce({
      data: {
        as_of: null,
        universe: 500,
        session_date: '2026-11-27',
        last_registered_at: '2026-11-27T21:00:00Z',
        excluded_not_comparable: 2,
        excluded_illiquid: 1,
        gainers: [{ ticker: 'NVDA', name: 'NVIDIA', sector: 'Technology', currency: 'USD', price: 180, change_pct: 3.1, volume: 1000, date: '2026-11-27', registered_at: null }],
        losers: [],
        most_active: [],
      },
      error: null,
    });
    mocks.getTickerContext.mockResolvedValueOnce({ portfolioTickers: ['NVDA'], watchlistTickers: [], availability: { portfolio: true, watchlist: true } });
    const html = await renderHtml({ vista: 'subidas' });
    expect(html).toContain('NVDA');
  });

  it('vista activas con universo 0: sin movers', async () => {
    mocks.getMarketMoversResult.mockResolvedValueOnce({
      data: { as_of: null, universe: 0, session_date: null, gainers: [], losers: [], most_active: [] },
      error: null,
    });
    const html = await renderHtml({ vista: 'activas' });
    expect(html).not.toContain('NVDA');
  });

  it('vista subidas con backend caído: BackendOffline de la vista', async () => {
    mocks.getMarketMoversResult.mockResolvedValueOnce({ data: null, error: new AppError('sin red', 'EXTERNAL_API_ERROR', 503) });
    const html = await renderHtml({ vista: 'bajadas' });
    expect(html).toContain('Reintentar');
  });

  it('vista régimen: pestañas + componente de régimen', async () => {
    const html = await renderHtml({ vista: 'regimen' });
    expect(html).toContain('market-regime-stub');
  });

  it.each([
    { locale: 'es', title: 'Motor de análisis', cta: 'Abrir screeners', coverage: 'Resultados del filtro: 0 · Cobertura: N/D', unsupported: ['35 grandes valores', '2.138', 'filtros guardados y avisos', 'evalúa todo el mercado'] },
    { locale: 'en', title: 'Analysis engine', cta: 'Open screeners', coverage: 'Filter results: 0 · Coverage: N/A', unsupported: ['35 US large caps', '2,138', 'saved filters and alerts', 'evaluates the whole market'] },
  ])('enlaza al motor y no promete cobertura sin verificar ($locale)', async ({ locale, title, cta, coverage, unsupported }) => {
    mocks.locale = locale;
    mocks.getScreenerStocksRealWithStatus.mockResolvedValueOnce(screenerOk([], { universeSize: null }));
    const doc = new DOMParser().parseFromString(await renderHtml(), 'text/html');
    const cardTitle = Array.from(doc.querySelectorAll('h3')).find(node => node.textContent?.trim() === title);
    expect(cardTitle).toBeDefined();
    const link = Array.from(cardTitle?.parentElement?.querySelectorAll('a') ?? []).find(node => node.textContent?.trim() === cta);
    expect(link?.getAttribute('href')).toBe('/screener?tab=filtros');
    expect(doc.body.textContent).toContain(coverage);
    for (const claim of unsupported) expect(doc.body.textContent).not.toContain(claim);
  });
});
