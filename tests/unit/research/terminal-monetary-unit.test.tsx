import { render, screen, within } from '@testing-library/react';
import { expect, it } from 'vitest';
import { FinancialTerminalSection, type FinancialTerminalData } from '@/components/research/sections/FinancialTerminalSection';
import { LocaleProvider } from '@/lib/i18n/client';
import { buildFundamentalOverlay } from '@/lib/research/fundamental-overlay';
import { annualSummary, precedingThreeAnnualCloses } from '@/lib/research/terminal-summary';

type Point = FinancialTerminalData['metrics'][number]['series'][number];
const rows = (unit: string): Point[] => [2022, 2023, 2024, 2025].map((year, i) => ({
    id: year, period: `${year}-12-31:FY`, fiscal_year: year, fiscal_quarter: 'FY', frequency: 'annual',
    comparison_basis: 'sec-us-gaap-assets', value: i === 3 ? '2500100.125' : 100 + i,
    unit, status: 'reported', segment: 'consolidated', confidence: 1, source: { type: 'SEC' }, formula: null,
}));
const terminal = (series: Point[], metric = 'total_assets'): FinancialTerminalData => ({
    ticker: 'FIXTURE', company: 'Synthetic issuer', years: 4, periodicity: 'annual',
    range: { from_fiscal_year: 2022, to_fiscal_year: 2025 }, coverage: { percent: 100, available: 1, requested: 1, missing: [] },
    metrics: [{ metric, status: 'available', definition: '', canonical_formula: null, definition_version: null,
        periods: series.length, segments: ['consolidated'], missing_reason: null, series }],
});

it.each([
    ['es', '2.500.100,125', 'Unidad no verificada', 'Publicado'],
    ['en', '2,500,100.125', 'Unit not verified', 'Reported'],
] as const)('Terminal %s separa la unidad de la procedencia y no compara las cifras', (locale, value, warning, status) => {
    const { container } = render(<FinancialTerminalSection terminal={terminal(rows('XYZ_millions'))} locale={locale} years={4} periodicity="annual" />);
    const row = screen.getByText(value).closest('tr')!;
    const cell = screen.getByText(value).closest('td')!;
    expect(within(cell).getByText(warning)).toBeVisible();
    expect(within(row).getByText(status)).toBeVisible();
    expect(container).not.toHaveTextContent('XYZ');
    expect(screen.queryByTestId('terminal-annual-summary')).not.toBeInTheDocument();
    expect(screen.queryByTestId('terminal-preceding-annual-closes')).not.toBeInTheDocument();
});

it.each(['XYZ', 'XYZ_millions', '', 'XYZ/share'])('no agrega ni indexa una serie cuya última unidad es %j', (unit) => {
    const unverified = rows(unit);
    expect(annualSummary(unverified)).toBeNull();
    expect(buildFundamentalOverlay([{ metric: 'revenue', series: unverified }, { metric: 'operating_margin', series: unverified }], [])).toEqual([]);
    const mixed = [...rows('USD').slice(0, 3), unverified[3]];
    expect(annualSummary(mixed)).toBeNull();
    expect(buildFundamentalOverlay([{ metric: 'revenue', series: mixed }], [])).toEqual([]);
});

it('requiere una divisa principal para los cuatro cierres; mantiene series reconocidas', () => {
    expect(precedingThreeAnnualCloses(rows('XYZ'))).toBeNull();
    expect(precedingThreeAnnualCloses(rows('USD'))).toMatchObject({ unit: 'USD', mean: 101 });
    expect(annualSummary(rows('GBP'))).toMatchObject({ unit: 'GBP', years: 4 });
    expect(buildFundamentalOverlay([{ metric: 'revenue', series: rows('GBp') }], [])[0]).toMatchObject({ id: 'revenue' });
});


it.each([
    ['es', /^15,0\s?%$/, 'Unidad no verificada'],
    ['en', '15.0%', 'Unit not verified'],
] as const)('Terminal %s conserva pct en la fila y el resumen sin avisos falsos', (locale, value, warning) => {
    const series = rows(' PCT ').slice(0, 2).map((point, i) => ({ ...point, value: i === 0 ? 15 : 18 }));
    render(<LocaleProvider locale={locale}><FinancialTerminalSection terminal={terminal(series, 'operating_margin')} locale={locale} years={2} periodicity="annual" /></LocaleProvider>);
    expect(screen.getByText(value)).toBeVisible();
    expect(screen.getByTestId('terminal-annual-summary')).toBeVisible();
    expect(screen.queryByText(warning)).not.toBeInTheDocument();
    expect(within(screen.getByTestId('fundamental-overlay')).getByText(/\+3 pp/)).toBeVisible();
    expect(annualSummary(series)).toMatchObject({ unit: 'PCT', years: 2, cagr: null, cagrReason: 'ratio' });
});

it.each([
    ['pct', 0.9, 1.2], [' PCT ', 0.9, 1.2], ['porcentaje', 0.9, 1.2],
    ['decimal', 0.009, 0.012], ['basis_points', 90, 120], ['bps', 90, 120],
] as const)('el gráfico lee la unidad explícita %j antes que la magnitud', (unit, from, to) => {
    const series = rows(unit).slice(0, 2).map((point, i) => ({ ...point, value: i === 0 ? from : to }));
    const [margin] = buildFundamentalOverlay([{ metric: 'operating_margin', series }], []);
    expect(margin.id).toBe('margin');
    expect(margin.points[0].value).toBeCloseTo(0.9);
    expect(margin.points[1].value).toBeCloseTo(1.2);
    expect(margin.ppChange).toBeCloseTo(0.3);
});


it.each(['pure', ' PURE '])('el margen %j mantiene escala de fracción a ambos lados del umbral', (unit) => {
    const series = rows(unit).slice(0, 2).map((point, i) => ({ ...point, value: i === 0 ? -2 : -1 }));
    const [margin] = buildFundamentalOverlay([{ metric: 'operating_margin', series }], []);
    expect(margin.points.map((point) => point.value)).toEqual([-200, -100]);
    expect(margin.ppChange).toBe(100);
});
