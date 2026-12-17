import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { FinancialTerminalSection, type FinancialTerminalData } from '@/components/research/sections/FinancialTerminalSection';
import { sortTerminalSeries, terminalMetricProvenance, terminalSourceCategory } from '@/lib/research/terminal-provenance';

const point = (extra: Record<string, unknown> = {}) => ({
  period: 'FY2025', fiscal_year: 2025, fiscal_quarter: 'FY', frequency: 'annual',
  value: 100, unit: 'USD', status: 'reported', segment: 'consolidated', confidence: 1,
  published_at: '2026-02-12', computed_at: null,
  source: { type: 'SEC', url: 'https://example.com/filing', title: 'Provider brand' },
  ...extra,
});

describe('terminalSourceCategory', () => {
  it('clasifica sin marca: regulatorio, no oficial, calculado, otra, desconocida', () => {
    expect(terminalSourceCategory('SEC')).toBe('official');
    expect(terminalSourceCategory('esef')).toBe('official');
    expect(terminalSourceCategory('YAHOO_FUNDAMENTALS')).toBe('unofficial');
    expect(terminalSourceCategory('calculated_metric')).toBe('calculated');
    expect(terminalSourceCategory('FMP')).toBe('other');
    expect(terminalSourceCategory('')).toBe('unknown');
    expect(terminalSourceCategory(null)).toBe('unknown');
    expect(terminalSourceCategory('constructor')).toBe('other');
  });
});

describe('terminalMetricProvenance', () => {
  it('último periodo, rango de ejercicios, mezcla de fuentes y frescura', () => {
    const series = [
      point({ period: 'FY2023', fiscal_year: 2023, published_at: '2024-02-10' }),
      point({ period: 'FY2024', fiscal_year: 2024, published_at: '2025-02-11', source: { type: 'YAHOO_FUNDAMENTALS' } }),
      point({}),
      point({ period: 'FY2025', value: null, published_at: '2026-03-01' }),
    ];
    const provenance = terminalMetricProvenance(series, new Date('2026-03-14T00:00:00Z'));
    expect(provenance.latest?.period).toBe('FY2025');
    expect([provenance.fiscalYears, provenance.firstFiscalYear, provenance.lastFiscalYear]).toEqual([3, 2023, 2025]);
    expect(provenance.sourceMix).toEqual({ official: 2, unofficial: 1 });
    expect(provenance.latestPublishedAt).toBe('2026-02-12');
    expect(provenance.publishedAgeDays).toBe(30);
    expect(provenance.freshness).toBe('fresh');
  });

  it('sin fecha de publicación la frescura es desconocida, nunca fresca por defecto', () => {
    const provenance = terminalMetricProvenance([point({ published_at: null })], new Date('2026-03-14T00:00:00Z'));
    expect(provenance.latestPublishedAt).toBeNull();
    expect(provenance.publishedAgeDays).toBeNull();
    expect(provenance.freshness).toBe('unknown');
  });

  it('publicación de hace más de un ciclo anual = stale; fecha futura no cuenta como edad', () => {
    expect(terminalMetricProvenance([point({ published_at: '2024-01-01' })], new Date('2026-03-14T00:00:00Z')).freshness).toBe('stale');
    const future = terminalMetricProvenance([point({ published_at: '2027-01-01' })], new Date('2026-03-14T00:00:00Z'));
    expect(future.publishedAgeDays).toBeNull();
    expect(future.freshness).toBe('unknown');
  });

  it('ordena trimestres dentro del ejercicio y el FY al final', () => {
    const sorted = sortTerminalSeries([
      point({ period: 'FY2025' }),
      point({ period: 'Q2 2025', fiscal_quarter: 'Q2', frequency: 'quarterly' }),
      point({ period: 'Q4 2024', fiscal_year: 2024, fiscal_quarter: 'Q4', frequency: 'quarterly' }),
    ]);
    expect(sorted.map((p) => p.period)).toEqual(['Q4 2024', 'Q2 2025', 'FY2025']);
  });
});

describe('FICHA-12: publicación en el futuro no se lee «hace 0 días»', () => {
  it('fecha futura: se publica la fecha sin paréntesis de edad (es y en)', () => {
    const future = new Date(Date.now() + 3 * 86_400_000).toISOString().slice(0, 10);
    const terminal = {
      coverage: { percent: 100, available: 1, requested: 1 }, periodicity: 'annual',
      metrics: [{
        metric: 'revenue', status: 'available', definition: 'Revenue', canonical_formula: null,
        periods: 1, segments: [], series: [{ id: 1, ...point({ published_at: future }) }],
      }],
    } as unknown as FinancialTerminalData;
    const { unmount } = render(<FinancialTerminalSection locale="es" metrics="revenue" periodicity="annual" terminal={terminal} years={10} />);
    expect(screen.getByTestId('terminal-provenance').textContent).toContain('publicado el');
    expect(screen.getByTestId('terminal-provenance').textContent).not.toMatch(/hace \d+ días/);
    unmount();
    render(<FinancialTerminalSection locale="en" metrics="revenue" periodicity="annual" terminal={terminal} years={10} />);
    expect(screen.getByTestId('terminal-provenance').textContent).toContain('published on');
    expect(screen.getByTestId('terminal-provenance').textContent).not.toMatch(/days ago/);
  });

  it('fecha pasada conserva la edad exacta', () => {
    const past = new Date(Date.now() - 30 * 86_400_000).toISOString().slice(0, 10);
    const terminal = {
      coverage: { percent: 100, available: 1, requested: 1 }, periodicity: 'annual',
      metrics: [{
        metric: 'revenue', status: 'available', definition: 'Revenue', canonical_formula: null,
        periods: 1, segments: [], series: [{ id: 1, ...point({ published_at: past }) }],
      }],
    } as unknown as FinancialTerminalData;
    render(<FinancialTerminalSection locale="es" metrics="revenue" periodicity="annual" terminal={terminal} years={10} />);
    expect(screen.getByTestId('terminal-provenance').textContent).toMatch(/hace (29|30|31) días/);
  });
});

describe('FinancialTerminalSection procedencia', () => {
  it('muestra fuente por categoría y fecha por cifra, último periodo primero y presets de historial', () => {
    const terminal = {
      coverage: { percent: 100, available: 1, requested: 1 }, periodicity: 'annual',
      metrics: [{
        metric: 'revenue', status: 'available', definition: 'Revenue', canonical_formula: null,
        periods: 2, segments: [], series: [
          { id: 1, ...point({ period: 'FY2024', fiscal_year: 2024, value: 90, published_at: '2025-02-11' }) },
          { id: 2, ...point({}) },
        ],
      }],
    } as unknown as FinancialTerminalData;
    render(<FinancialTerminalSection locale="es" metrics="revenue" periodicity="annual" terminal={terminal} years={10} />);
    expect(screen.getByRole('columnheader', { name: 'Fuente' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Publicado' })).toBeInTheDocument();
    expect(document.body.textContent).toContain('documento regulatorio (2)');
    expect(document.body.textContent).not.toMatch(/Provider brand|SEC/);
    expect(screen.getAllByRole('link', { name: 'ver documento' })).toHaveLength(2);
    const rows = screen.getAllByRole('row');
    expect(rows[1].textContent).toContain('Ejercicio 2025');
    expect(screen.getByTestId('terminal-provenance').textContent).toContain('Último periodo: Ejercicio 2025');
    const form = screen.getByRole('form', { name: 'Configurar el terminal financiero' }) as HTMLFormElement;
    expect(form).toHaveAttribute('action', '#terminal');
    expect(new FormData(form).get('view')).toBe('valoracion');
    expect(screen.getByTestId('terminal-history-preset-20')).toHaveAttribute('href', '?view=valoracion&years=20&periodicity=annual&metrics=revenue#terminal');
    expect(screen.getByTestId('terminal-history-preset-10')).toHaveAttribute('aria-current', 'true');
  });
});

it.each([['es', '250,75 ¢', 'N/D'], ['en', '250.75 ¢', 'N/A']] as const)(
  'respeta los centavos declarados y el dato nulo en Terminal (%s)', (locale, amount, missing) => {
    const terminal = {
      coverage: { percent: 100, available: 1, requested: 1 }, periodicity: 'annual',
      metrics: [{ metric: 'revenue', status: 'available', definition: 'Revenue', canonical_formula: null,
        periods: 2, segments: [], series: [
          { id: 1, ...point({ value: 250.75, unit: 'USC' }) },
          { id: 2, ...point({ period: 'FY2024', fiscal_year: 2024, value: null, unit: 'USC' }) },
        ],
      }],
    } as unknown as FinancialTerminalData;
    render(<FinancialTerminalSection locale={locale} metrics="revenue" periodicity="annual" terminal={terminal} years={10} />);
    expect(screen.getByRole('cell', { name: amount })).toBeInTheDocument();
    expect(screen.getAllByRole('cell', { name: missing }).length).toBeGreaterThan(0);
  },
);
