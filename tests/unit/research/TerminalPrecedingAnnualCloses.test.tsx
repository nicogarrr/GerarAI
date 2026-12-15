import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { FinancialTerminalSection, type FinancialTerminalData } from '@/components/research/sections/FinancialTerminalSection';
import { precedingThreeAnnualCloses } from '@/lib/research/terminal-summary';

type Point = FinancialTerminalData['metrics'][number]['series'][number];
const row = (year: number, value: Point['value'], extra: Partial<Point> = {}): Point => ({
  id: year, period: `${year}-12-31:FY`, fiscal_year: year, fiscal_quarter: 'FY', frequency: 'annual',
  comparison_basis: 'sec-us-gaap-assets', value, unit: 'USD', status: 'reported', segment: 'consolidated',
  confidence: 1, source: { type: 'SEC' }, formula: null, ...extra,
});
const rows = [row(2021, 200), row(2022, 300), row(2023, 400), row(2024, 520)];
const terminal = (series: Point[], metric = 'total_assets'): FinancialTerminalData => ({
  ticker: 'SYNTH', company: 'Synthetic Issuer', years: 4, periodicity: 'annual',
  range: { from_fiscal_year: 2021, to_fiscal_year: 2024 }, coverage: { percent: 100, available: 1, requested: 1, missing: [] },
  metrics: [{ metric, status: 'available', definition: '', canonical_formula: null, definition_version: null, periods: series.length,
    segments: ['consolidated'], missing_reason: null, series }],
});

describe('comparison with the three preceding SEC annual closes', () => {
  it('uses exactly three consecutive preceding years and excludes the latest from the mean', () => {
    expect(precedingThreeAnnualCloses([...rows, row(2020, 50), row(2024, 999, { segment: 'Europe' })]))
      .toEqual({ unit: 'USD', year: 2024, value: 520, from: 2021, to: 2023, mean: 300 });
  });

  it('shows valid zero amounts without computing a relative change', () => {
    expect(precedingThreeAnnualCloses(rows.map((point) => ({ ...point, value: 0 }))))
      .toMatchObject({ mean: 0, value: 0 });
  });

  it.each([
    ['missing', [rows[0], rows[2], rows[3]]],
    ['gap', [row(2020, 200), ...rows.slice(1)]],
    ['duplicate', [...rows, row(2021, 201)]],
    ['currency', [row(2021, 200, { unit: 'EUR' }), ...rows.slice(1)]],
    ['basis', [row(2021, 200, { comparison_basis: undefined }), ...rows.slice(1)]],
    ['inferred latest', [...rows, row(2025, 500, { status: 'calculated' })]],
    ['unknown period', [row(2021, 200, { period: 'FY2021' }), ...rows.slice(1)]],
    ['shifted fiscal close', [row(2021, 200, { period: '2021-10-31:FY' }), ...rows.slice(1)]],
    ['blank value', [row(2021, ''), ...rows.slice(1)]],
  ] satisfies [string, Point[]][])('declines comparison for %s', (_name, points) => {
    expect(precedingThreeAnnualCloses(points)).toBeNull();
  });

  it('adds a separate comparison without changing the existing all-years mean', () => {
    render(<FinancialTerminalSection locale="es" periodicity="annual" terminal={terminal(rows)} years={4} />);
    expect(screen.getByTestId('terminal-annual-summary')).toHaveTextContent(/4 ejercicios.*media 355/);
    expect(screen.getByTestId('terminal-preceding-annual-closes')).toHaveTextContent(/FY \(último ejercicio\) 2024: 520.*3 ejercicios \(2021–2023\) · media 300/);
  });

  it('does not render an unsupported comparison in English or for another series', () => {
    render(<FinancialTerminalSection locale="en" periodicity="annual" terminal={terminal(rows)} years={4} />);
    render(<FinancialTerminalSection locale="es" periodicity="annual" terminal={terminal(rows, 'revenue')} years={4} />);
    expect(screen.queryByTestId('terminal-preceding-annual-closes')).toBeNull();
  });
});
