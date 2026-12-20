vi.mock('next/navigation', () => ({
  usePathname: () => '/portfolio/intelligence',
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), back: vi.fn(), prefetch: vi.fn() }),
}));
vi.mock('next/headers', () => ({
    cookies: async () => ({ get: () => undefined }),
    headers: async () => new Headers({ 'accept-language': 'es-ES' }),
}));
vi.mock('@/lib/auth/require-user', () => ({
  requireAuthenticatedUser: async () => ({ id: 'synthetic-intelligence', tradingHorizon: null }),
}));
import { render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const getPortfolioIntelligence = vi.fn();
const getPortfolioRiskMatrix = vi.fn();
vi.mock('@/lib/actions/research-tools.actions', () => ({
  getPortfolioIntelligence: (...a: unknown[]) => getPortfolioIntelligence(...a),
  getPortfolioRiskMatrix: (...a: unknown[]) => getPortfolioRiskMatrix(...a),
}));

import PortfolioIntelligencePage from '@/app/(root)/portfolio/intelligence/page';

/** Valor asimétrico por celda ORIGINAL (i,j), visible con 2 decimales. */
const cellValue = (i: number, j: number) => ((i * 7 + j * 3) % 97) / 100;
const es2 = (v: number) => v.toFixed(2).replace('.', ',');

const sym = (i: number) => `T${String(i).padStart(3, '0')}`;

/** N posiciones: el peso crece con el índice, así que las MAYORES van al
    final del filing. */
function build(n: number, weightOf: (i: number) => number | null = (i) => i, pnlOf: (i: number) => number | null = (i) => i) {
  const tickers = Array.from({ length: n }, (_, i) => sym(i + 1));
  const correlations: Record<string, Record<string, number | null>> = {};
  const observations: Record<string, Record<string, number>> = {};
  tickers.forEach((l, i) => {
    correlations[l] = {};
    observations[l] = {};
    tickers.forEach((r, j) => {
      correlations[l][r] = cellValue(i, j);
      observations[l][r] = 100;
    });
  });
  const data = {
    as_of: '2026-12-03',
    base_currency: 'EUR',
    horizon_years: 5,
    attribution: {
      excluded_partial_histories: [],
      period_start: null,
      period_end: null,
      portfolio_components: {},
      positions: tickers.map((ticker, i) => ({ ticker, weight: weightOf(i + 1), total_return: 0.1, components: {}, partial_history: false, period_start: null, period_end: null })),
    },
    benchmark: { status: 'missing_benchmark', symbol: 'SPY', observations: 0 },
    concentration: { herfindahl: 0.1, top_1: 0.1, top_3: 0.3, top_5: 0.5 },
    coverage: { positions: n, positions_with_full_horizon: n, positions_with_price_history: n, price_history_window_percent: 100, snapshot_returns: 10 },
    ledger_contribution: { base_currency: 'EUR', coverage: { positions: n, with_contribution: n }, positions: tickers.map((ticker, i) => ({ ticker, start_value: 1, end_value: 2, net_invested: 3, income: 4, contribution_pnl: pnlOf(i + 1), contribution_share: 0.01, reason: null })), total_pnl: null },
    accounting_attribution: { basis: 'ledger_fifo_accounting_v1', period_start: '2021-12-03', period_end: '2026-12-03', base_currency: 'EUR', total_pnl: null, components: { selection: null, entry_exit: null, fx: null, dividends: null, fees: null, taxes: null }, incomplete_components: ['selection', 'entry_exit', 'fx', 'dividends', 'fees', 'taxes'], external_net_flow: null, coverage: { positions: n, with_total: 0, reasons: { missing_ledger: n } }, positions: [] },
    performance: { annualized_return: 0.1, trace: { status: 'ok' }, twr: 0.1, twr_is_exact: true, xirr: 0.1 },
    risk: { beta: 1, calmar: 1, correlation_min_observations: 30, correlation_observations: observations, correlations, cvar_95: 0, max_drawdown: 0, sharpe: 1, sortino: 1, var_95: 0, volatility: 0.1 },
    xray: [],
  };
  // Matriz en las dos matrices con un valor DISTINTO por celda (i*1000+j)/1e6, para
  // comprobar que las celdas pintadas son las de la submatriz correcta.
  const matrix = tickers.map((_, i) => tickers.map((__, j) => cellValue(i, j)));
  const riskMatrix = {
    correlation: { source: 'shrunk_covariance', tickers, matrix },
    estimator: null,
    portfolio: null,
    positions: tickers.map((ticker, i) => ({ ticker, weight: weightOf(i + 1), included: true, sessions: 100, sessions_common: 100, fx_mode: 'none' })),
    warnings: [],
    window: { min_sessions: 30, sessions_common: 0 },
  };
  return { data, riskMatrix };
}


async function renderPage(n: number, opts: { weightOf?: (i: number) => number | null; pnlOf?: (i: number) => number | null; query?: Record<string, string> } = {}) {
  const { data, riskMatrix } = build(n, opts.weightOf, opts.pnlOf);
  getPortfolioIntelligence.mockResolvedValue(data);
  getPortfolioRiskMatrix.mockResolvedValue(riskMatrix);
  render(await PortfolioIntelligencePage({ searchParams: Promise.resolve(opts.query ?? {}) }));
}

const tableByCaption = (re: RegExp) => screen.getAllByRole('table').find((t) => re.test(t.querySelector('caption')?.textContent ?? '')) as HTMLElement;
const contributionTable = () => tableByCaption(/^Contribución a la P&L/);
const attributionTable = () => tableByCaption(/^Atribución heurística/);
const names = (t: HTMLElement) => within(t).getAllByRole('rowheader').map((h) => h.textContent);
const range = (from: number, to: number) => Array.from({ length: Math.abs(to - from) + 1 }, (_, k) => sym(from <= to ? from + k : from - k));
const hrefs = (re: RegExp) => screen.getAllByRole('link', { name: re }).map((l) => l.getAttribute('href'));

beforeEach(() => {
  window.matchMedia = ((query: string) => ({ matches: true, media: query, addEventListener: () => {}, removeEventListener: () => {}, addListener: () => {}, removeListener: () => {}, dispatchEvent: () => false, onchange: null })) as typeof window.matchMedia;
  getPortfolioIntelligence.mockReset();
  getPortfolioRiskMatrix.mockReset();
});

// 52 posiciones. P&L: T001 null y T003 null declarados ANTES que los ceros reales T002 y T004;
// T052 es una pérdida enorme (-500) declarada la ÚLTIMA; el resto crece con el índice.
const pnl52 = (i: number) => (i === 1 || i === 3 ? null : i === 2 || i === 4 ? 0 : i === 52 ? -500 : i);
// Pesos: T052 es una corta enorme (-0,9) declarada la última; el resto i/100.
const weight52 = (i: number) => (i === 52 ? -0.9 : i / 100);

describe('/portfolio/intelligence: tope de 50 filas en contribución y atribución', () => {
  it('contribución acotada: las 50 de mayor |P&L| (pérdida grande última entra), ceros reales antes que desconocidos declarados antes, con nota y enlace', async () => {
    await renderPage(52, { pnlOf: pnl52, weightOf: weight52 });
    expect(names(contributionTable())).toEqual([sym(52), ...range(51, 5), sym(2), sym(4)]);
    expect(screen.getByText(/Mostrando las 50 posiciones de mayor contribución al resultado \(valor absoluto\) de 52/)).toBeInTheDocument();
    expect(hrefs(/Mostrar las 52 posiciones/)).toContain('/portfolio/intelligence?years=5&benchmark=sp500&contribucion=todas');
  });

  it('atribución acotada: las 50 de mayor |peso| (corta grande última entra), con nota y enlace', async () => {
    await renderPage(52, { pnlOf: pnl52, weightOf: weight52 });
    expect(names(attributionTable())).toEqual([sym(52), ...range(51, 3)]);
    expect(screen.getByText(/Mostrando las 50 posiciones de mayor peso de 52\./)).toBeInTheDocument();
    expect(hrefs(/Mostrar las 52 posiciones/)).toContain('/portfolio/intelligence?years=5&benchmark=sp500&atribucion=todas');
  });

  it('parámetros independientes: contribucion=todas expande SOLO la contribución (orden de llegada) y atribucion=todas SOLO la atribución', async () => {
    await renderPage(52, { pnlOf: pnl52, weightOf: weight52, query: { contribucion: 'todas' } });
    expect(names(contributionTable())).toEqual(range(1, 52));
    expect(names(attributionTable())).toHaveLength(50);
  });

  it('atribucion=todas expande solo la atribución, en orden de llegada', async () => {
    await renderPage(52, { pnlOf: pnl52, weightOf: weight52, query: { atribucion: 'todas' } });
    expect(names(attributionTable())).toEqual(range(1, 52));
    expect(names(contributionTable())).toHaveLength(50);
  });

  it('enlaces simétricos: cada enlace conserva los años y el parámetro de la OTRA tabla, en los dos sentidos', async () => {
    // contribución expandida, atribución acotada: el enlace de atribución conserva contribucion=todas
    await renderPage(52, { pnlOf: pnl52, weightOf: weight52, query: { years: '3', contribucion: 'todas' } });
    expect(hrefs(/Mostrar las 52 posiciones/)).toEqual(['/portfolio/intelligence?years=3&benchmark=sp500&contribucion=todas&atribucion=todas']);
    expect(hrefs(/Mostrar solo las 50 mayores/)).toEqual(['/portfolio/intelligence?years=3&benchmark=sp500']);
  });

  it('atribución expandida, contribución acotada: el enlace de contribución conserva atribucion=todas y el de volver conserva contribucion', async () => {
    await renderPage(52, { pnlOf: pnl52, weightOf: weight52, query: { years: '3', atribucion: 'todas' } });
    expect(hrefs(/Mostrar las 52 posiciones/)).toEqual(['/portfolio/intelligence?years=3&benchmark=sp500&atribucion=todas&contribucion=todas']);
    expect(hrefs(/Mostrar solo las 50 mayores/)).toEqual(['/portfolio/intelligence?years=3&benchmark=sp500']);
  });

  it('las dos expandidas: cada «Mostrar solo las 50 mayores» conserva el parámetro de la otra', async () => {
    await renderPage(52, { pnlOf: pnl52, weightOf: weight52, query: { contribucion: 'todas', atribucion: 'todas' } });
    expect(hrefs(/Mostrar solo las 50 mayores/).sort()).toEqual(['/portfolio/intelligence?years=5&benchmark=sp500&atribucion=todas', '/portfolio/intelligence?years=5&benchmark=sp500&contribucion=todas']);
  });

  it('atribución contable: componentes en dinero con N/D, nunca cero inventado', async () => {
    await renderPage(3);
    const accounting = tableByCaption(/^Atribución contable/);
    expect(within(accounting).getByText(/Selección \(no realizado\)/)).toBeInTheDocument();
    expect(within(accounting).getByText(/Entrada\/salida/)).toBeInTheDocument();
    expect(within(accounting).getByText(/Impuestos \(retenciones\)/)).toBeInTheDocument();
    expect(within(accounting).getAllByText('N/D').length).toBeGreaterThanOrEqual(6);
  });

  it('con 50 posiciones o menos no hay recorte, nota ni enlaces', async () => {
    await renderPage(50);
    expect(names(contributionTable())).toHaveLength(50);
    expect(names(attributionTable())).toHaveLength(50);
    expect(screen.queryByText(/Mostrando las 50 posiciones/)).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /Mostrar las/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /Mostrar solo las/ })).not.toBeInTheDocument();
  });
});

it.each(['missing_benchmark', 'insufficient_overlap', 'calculated'])(
  'solo presenta un fallo de conversión si hay una comparación calculada (%s)',
  async (status) => {
    const { data, riskMatrix } = build(1);
    getPortfolioIntelligence.mockResolvedValue({
      ...data,
      benchmark: {
        ...data.benchmark,
        status,
        observations: status === 'calculated' ? 65 : 0,
        base_currency: 'EUR',
        portfolio_currency: 'EUR',
        currency_converted: false,
        missing_fx_currencies: status === 'calculated' ? ['USD'] : [],
      },
    });
    getPortfolioRiskMatrix.mockResolvedValue(riskMatrix);
    render(await PortfolioIntelligencePage({ searchParams: Promise.resolve({}) }));
    const warning = screen.queryByText(/No se ha podido convertir la serie completa a EUR/);
    if (status === 'calculated') expect(warning).toBeInTheDocument();
    else expect(warning).not.toBeInTheDocument();
  },
);
