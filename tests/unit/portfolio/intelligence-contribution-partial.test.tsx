vi.mock('next/navigation', () => ({
  usePathname: () => '/portfolio/intelligence',
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), back: vi.fn(), prefetch: vi.fn() }),
}));
vi.mock('next/headers', () => ({
    cookies: async () => ({ get: () => undefined }),
    headers: async () => new Headers({ 'accept-language': 'es-ES' }),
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


beforeEach(() => {
  window.matchMedia = ((query: string) => ({ matches: true, media: query, addEventListener: () => {}, removeEventListener: () => {}, addListener: () => {}, removeListener: () => {}, dispatchEvent: () => false, onchange: null })) as typeof window.matchMedia;
  getPortfolioIntelligence.mockReset();
  getPortfolioRiskMatrix.mockReset();
});

// Estado medido en prod (390 px): 1/6 calculables; KO con peso 100 % siendo la única.
const row = (ticker: string, over: Record<string, unknown> = {}) => ({
  ticker, start_value: null, end_value: 2356, net_invested: null, income: null, contribution_pnl: null, contribution_share: null, reason: 'missing_ledger', ...over,
});

async function renderPartial(rows: ReturnType<typeof row>[], coverage: { positions: number; with_contribution: number }) {
  const { data, riskMatrix } = build(6);
  (data as any).ledger_contribution = { base_currency: 'EUR', coverage, positions: rows, total_pnl: coverage.with_contribution ? 26 : null };
  getPortfolioIntelligence.mockResolvedValue(data);
  getPortfolioRiskMatrix.mockResolvedValue(riskMatrix);
  render(await PortfolioIntelligencePage({ searchParams: Promise.resolve({}) }));
}
const table = () => screen.getAllByRole('table').find((t) => /^Contribución a la P&L/.test(t.querySelector('caption')?.textContent ?? '')) as HTMLElement;
const prodRows = () => [
  row('AMZN'), row('GOOGL'), row('JPM'),
  row('KO', { start_value: 0, end_value: 89, net_invested: 62, income: 0, contribution_pnl: 26, contribution_share: 1, reason: null }),
  row('MSFT'), row('V'),
];

describe('/portfolio/intelligence: contribución con cobertura parcial', () => {
  it('KO no muestra 100 % cuando solo 1 de 6 es calculable: peso N/D con explicación', async () => {
    await renderPartial(prodRows(), { positions: 6, with_contribution: 1 });
    const ko = within(table()).getByRole('rowheader', { name: 'KO' }).closest('tr') as HTMLElement;
    expect(ko).not.toHaveTextContent('100,0');
    const cells = within(ko).getAllByRole('cell');
    expect(cells[cells.length - 1]).toHaveTextContent('N/D');
    expect(cells[cells.length - 1].querySelector('[title]')?.getAttribute('title')).toMatch(/solo 1 de 6 posiciones/);
    expect(cells[cells.length - 2]).toHaveTextContent('26');
  });
  it('el motivo se dice una vez en un resumen y no se repite en cada celda de P&L', async () => {
    await renderPartial(prodRows(), { positions: 6, with_contribution: 1 });
    const summary = screen.getByTestId('contribution-missing-summary');
    expect(summary).toHaveTextContent('Sin P&L: sin registro de transacciones (5).');
    expect(summary).toHaveTextContent('El peso sobre el total no se muestra');
    const amzn = within(table()).getByRole('rowheader', { name: 'AMZN' }).closest('tr') as HTMLElement;
    const pnl = within(amzn).getAllByRole('cell')[4];
    expect(pnl.firstChild?.textContent).toContain('N/D');
    expect(pnl.querySelector('span[title]')?.getAttribute('title')).toBe('sin registro de transacciones');
    expect(pnl.querySelector('.sr-only')?.textContent).toBe(' (sin registro de transacciones)');
    expect(within(table()).queryAllByText('N/D (sin registro de transacciones)')).toHaveLength(0);
  });
  it('varios motivos se cuentan y ordenan; motivo desconocido cae a «sin datos suficientes»', async () => {
    await renderPartial([row('A'), row('B', { reason: 'missing_fx' }), row('C', { reason: 'missing_fx' }), row('D', { reason: 'raro' }), row('E', { contribution_pnl: 5, contribution_share: 1, reason: null })], { positions: 5, with_contribution: 1 });
    expect(screen.getByTestId('contribution-missing-summary')).toHaveTextContent('Sin P&L: sin tipo de cambio (2), sin registro de transacciones (1), sin datos suficientes (1).');
  });
  it('con cobertura total el peso del backend se muestra y no hay resumen', async () => {
    await renderPartial([row('KO', { start_value: 0, end_value: 89, net_invested: 62, income: 0, contribution_pnl: 26, contribution_share: 0.6, reason: null }), row('V', { contribution_pnl: 14, contribution_share: 0.4, reason: null })], { positions: 2, with_contribution: 2 });
    expect(screen.queryByTestId('contribution-missing-summary')).not.toBeInTheDocument();
    const ko = within(table()).getByRole('rowheader', { name: 'KO' }).closest('tr') as HTMLElement;
    expect(ko).toHaveTextContent('60,0');
  });
  it('cobertura 0/0 (sin posiciones) no inventa nada', async () => {
    await renderPartial([], { positions: 0, with_contribution: 0 });
    expect(screen.queryByTestId('contribution-missing-summary')).not.toBeInTheDocument();
  });
});
