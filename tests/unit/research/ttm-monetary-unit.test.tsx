import { render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import { TtmPanel } from '@/components/research/TtmPanel';
import type { ResearchTtm, ResearchTtmMetric } from '@/lib/research/ttm-display';

// ttm_service._serialize forwards the fact's unit (filer CNY/share, not
// the listing's currency). The second fact simulates bad provider metadata.
const base: ResearchTtmMetric = {
    metric: 'eps_diluted', value: '3.10', unit: 'CNY/share', basis: 'TTM',
    label: 'TTM', provenance: 'OFICIAL', period_end: '2026-09-30', fact_ids: [1, 2, 3, 4],
};
const ttm: ResearchTtm = {
    ticker: 'FIXTURE', as_of: '2026-12-17', formula: '',
    metrics: [base, { ...base, metric: 'revenue', value: '2500100.125', unit: 'XYZ_millions' },
        { ...base, metric: 'operating_income', value: '0.9', unit: 'pct' }],
};

it.each([
    ['es', /3,10.*(?:CN¥|CNY)\/acción/, '2.500.100,125', 'Unidad no verificada', /hasta 30\/09\/2026/],
    ['en', /(?:CN¥|CNY).*3\.10\/share/, '2,500,100.125', 'Unit not verified', /through 2026-09-30|to 2026-09-30|2026-09-30/],
] as const)('TTM %s conserva divisa de reporte y muestra la cifra sin unidad inventada', (locale, eps, neutral, warning, period) => {
    const { container } = render(<TtmPanel locale={locale} ttm={ttm} />);
    expect(screen.getByText(eps)).toBeVisible();
    const unverified = screen.getByText(neutral);
    expect(unverified).toBeVisible();
    expect(screen.getByText(warning).parentElement).toBe(unverified.parentElement);
    expect(screen.getAllByText(warning)).toHaveLength(1);
    expect(screen.getByText(locale === 'es' ? /^0,9\s?%$/ : '0.9%')).toBeVisible();
    expect(screen.getAllByText(period)).not.toHaveLength(0);
    expect(container).not.toHaveTextContent('XYZ');
});
