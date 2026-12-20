vi.mock('next/navigation', () => ({
  usePathname: () => '/portfolio/intelligence',
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), back: vi.fn(), prefetch: vi.fn() }),
}));
vi.mock('next/headers', () => ({
    cookies: async () => ({ get: () => undefined }),
    headers: async () => new Headers({ 'accept-language': 'es-ES' }),
}));
import { act, render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => null }));
const getPortfolioIntelligence = vi.fn();
const getPortfolioRiskMatrix = vi.fn();
vi.mock('@/lib/actions/research-tools.actions', () => ({
  getPortfolioIntelligence: (...a: unknown[]) => getPortfolioIntelligence(...a),
  getPortfolioRiskMatrix: (...a: unknown[]) => getPortfolioRiskMatrix(...a),
}));

import { AppError } from '@/lib/types/errors';
import PortfolioIntelligencePage from '@/app/(root)/portfolio/intelligence/page';

/** Valor asimétrico por celda ORIGINAL (i,j), visible con 2 decimales. */
const cellValue = (i: number, j: number) => ((i * 7 + j * 3) % 97) / 100;
const es2 = (v: number) => v.toFixed(2).replace('.', ',');

const sym = (i: number) => `T${String(i).padStart(3, '0')}`;

/** N posiciones: el peso crece con el índice, así que las MAYORES van al
    final del filing. */
function build(n: number, weightOf: (i: number) => number | null = (i) => i) {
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
    ledger_contribution: { base_currency: 'EUR', coverage: { positions: 0, with_contribution: 0 }, positions: [], total_pnl: null },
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

async function renderPage(n: number, weightOf?: (i: number) => number | null) {
  const { data, riskMatrix } = build(n, weightOf);
  getPortfolioIntelligence.mockResolvedValue(data);
  getPortfolioRiskMatrix.mockResolvedValue(riskMatrix);
  const page = await PortfolioIntelligencePage({ searchParams: Promise.resolve({}) });
  await act(async () => { render(page); });
}

const tables = () => screen.getAllByRole('table');
const matrixTables = () => tables().filter((t) => /correlaci/i.test(t.querySelector('caption')?.textContent ?? ''));
const colHeaders = (t: HTMLElement) => within(t).getAllByRole('columnheader').map((h) => h.textContent).filter((t) => /^T\d{3}$/.test(t ?? ''));
const rowHeaders = (t: HTMLElement) => within(t).getAllByRole('rowheader').map((h) => h.textContent);

beforeEach(() => {
  window.matchMedia = ((query: string) => ({ matches: true, media: query, addEventListener: () => {}, removeEventListener: () => {}, addListener: () => {}, removeListener: () => {}, dispatchEvent: () => false, onchange: null })) as typeof window.matchMedia;
  getPortfolioIntelligence.mockReset();
  getPortfolioRiskMatrix.mockReset();
});

describe('/portfolio/intelligence: tope de las matrices de correlación', () => {
  it('pinta el retorno confirmado sin esperar a la matriz y la incorpora una sola vez', async () => {
    const { data, riskMatrix } = build(3);
    getPortfolioIntelligence.mockResolvedValue(data);
    let resolveRisk!: (value: typeof riskMatrix) => void;
    getPortfolioRiskMatrix.mockReturnValue(new Promise((resolve) => { resolveRisk = resolve; }));
    const pending = PortfolioIntelligencePage({ searchParams: Promise.resolve({}) });
    try {
      const rendered = await Promise.race([
        pending,
        new Promise<null>((resolve) => setTimeout(() => resolve(null), 150)),
      ]);
      expect(rendered).not.toBeNull();
      await act(async () => { render(rendered); });
      expect(screen.getAllByText('10,0 %').length).toBeGreaterThan(0);
      expect(matrixTables()).toHaveLength(1);
      await act(async () => { resolveRisk(riskMatrix); });
      expect(matrixTables()).toHaveLength(2);
      expect(getPortfolioRiskMatrix).toHaveBeenCalledTimes(1);
    } finally {
      resolveRisk?.(riskMatrix);
    }
  });

  it('conserva los retornos y ofrece reintento de la matriz si solo falla esa lectura', async () => {
    const { data } = build(3);
    getPortfolioIntelligence.mockResolvedValue(data);
    getPortfolioRiskMatrix.mockRejectedValue(new AppError('sin datos de riesgo', 'RESEARCH_API_ERROR', 503));
    const page = await PortfolioIntelligencePage({ searchParams: Promise.resolve({ years: '3' }) });
    await act(async () => { render(page); });
    expect(screen.getAllByText('10,0 %').length).toBeGreaterThan(0);
    expect(matrixTables()).toHaveLength(1);
    expect(screen.getByRole('link', { name: 'Reintentar' })).toHaveAttribute('href', '/portfolio/intelligence?years=3&benchmark=sp500');
  });

  it('con 40 posiciones pinta las 25 de mayor peso (las últimas del filing) en filas Y columnas de ambas matrices, con nota', async () => {
    await renderPage(40);
    const ms = matrixTables();
    expect(ms).toHaveLength(2);
    const expected = Array.from({ length: 25 }, (_, i) => sym(i + 16));
    for (const m of ms) {
      expect(rowHeaders(m)).toEqual(expected);
      expect(colHeaders(m)).toEqual(expected);
      expect(within(m).getAllByRole('cell')).toHaveLength(25 * 25);
      expect(within(m).queryByText(sym(1))).not.toBeInTheDocument();
    }
    expect(screen.getAllByText(/Mostrando las 25 posiciones de mayor peso de 40/)).toHaveLength(2);
  });

  it('con 25 posiciones o menos no hay recorte ni nota', async () => {
    await renderPage(25);
    for (const m of matrixTables()) expect(rowHeaders(m)).toHaveLength(25);
    expect(screen.queryByText(/Mostrando las/)).not.toBeInTheDocument();
  });

  it('es una submatriz: cada celda pintada es la celda ORIGINAL (fila e columna de la misma selección), en las dos matrices', async () => {
    await renderPage(40);
    for (const m of matrixTables()) {
    const rows = within(m).getAllByRole('row').slice(1);
    expect(rows).toHaveLength(25);
    rows.forEach((row, r) => {
      const texts = within(row).getAllByRole('cell').map((c) => c.textContent);
      // vista 0..24 ↔ posiciones originales 15..39
      const expected = Array.from({ length: 25 }, (_, c) => es2(cellValue(r + 15, c + 15)));
      expect(texts).toEqual(expected);
    });
    }
  });

  it('pesos nulos (desconocidos) caen por debajo de un cero real aunque se declaren antes', async () => {
    // posiciones 1..3 sin peso (null), 4 con cero real, 5..30 con peso 1: cap 25 → entra el cero real, caen 2 de los nulos.
    await renderPage(30, (i) => (i <= 3 ? null : i === 4 ? 0 : 1));
    const m = matrixTables()[0];
    const names = rowHeaders(m);
    expect(names).toHaveLength(25);
    expect(names).toContain(sym(5));
    expect(names).not.toContain(sym(1));
    expect(names).not.toContain(sym(2));
  });

  it.each([
    ['shrunk_covariance', 'Ledoit-Wolf', /encogida/],
    ['pearson_pairwise_min_20', 'Pearson por pares', /Pearson por pares/],
    ['metodo_futuro', 'N/D', /Matriz de riesgo/],
    [undefined, 'N/D', /Matriz de riesgo/],
  ] as const)('la región y la tabla anuncian el método recibido: %s', async (source, badge, method) => {
    const { data, riskMatrix } = build(3);
    getPortfolioIntelligence.mockResolvedValue(data);
    getPortfolioRiskMatrix.mockResolvedValue({
      ...riskMatrix, as_of: '2026-12-10', correlation: { ...riskMatrix.correlation, source },
    });
    const page = await PortfolioIntelligencePage({ searchParams: Promise.resolve({}) });
  await act(async () => { render(page); });
    const heading = screen.getByRole('heading', { name: 'Matriz de riesgo' });
    const section = within(heading.closest('section')!);
    expect(section.getByText(badge)).toBeInTheDocument();
    const region = section.getByRole('region', { name: method });
    expect(region).toHaveAttribute('tabindex', '0');
    const risk = within(region).getByRole('table', { name: method });
    expect(rowHeaders(risk)).toEqual(colHeaders(risk));
    if (source !== 'shrunk_covariance') {
      expect(region).not.toHaveAccessibleName(/encogida/);
      expect(risk).not.toHaveAccessibleName(/encogida/);
    }
    const daily = screen.getByRole('heading', { name: 'Correlaciones de retornos' }).closest('section')!;
    expect(daily.querySelector('time')).toHaveAttribute('datetime', '2026-12-03');
    expect(heading.closest('section')?.querySelector('time')).toHaveAttribute('datetime', '2026-12-10');
  });

  it('no sustituye la falta de histórico por un cero ni cruza celdas entre las dos matrices', async () => {
    const { data, riskMatrix } = build(3);
    data.risk.correlations.T003.T002 = null;
    data.risk.correlation_observations.T003.T002 = 7;
    data.risk.correlations.T003.T001 = 0;
    riskMatrix.correlation.matrix[2][1] = -0.54;
    getPortfolioIntelligence.mockResolvedValue(data);
    getPortfolioRiskMatrix.mockResolvedValue(riskMatrix);
    const page = await PortfolioIntelligencePage({ searchParams: Promise.resolve({}) });
  await act(async () => { render(page); });
    const [daily, risk] = matrixTables();
    const cells = (table: HTMLElement) => within(within(table).getByRole('rowheader', { name: 'T003' }).closest('tr')!).getAllByRole('cell');
    expect(cells(daily)[0]).toHaveTextContent('0,00');
    expect(cells(daily)[1]).toHaveTextContent('N/D');
    expect(cells(daily)[1]).toHaveAttribute('title', 'Histórico insuficiente: 7 sesiones compartidas (mínimo 30)');
    expect(cells(risk)[1]).toHaveTextContent('-0,54');
    expect(cells(risk)[1]).not.toHaveAttribute('title');
  });
});
