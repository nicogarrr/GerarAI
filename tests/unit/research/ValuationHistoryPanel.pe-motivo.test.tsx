import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { ValuationHistoryPanel } from '@/components/research/ValuationHistoryPanel';
import type { ValuationHistoryResponse } from '@/lib/research/valuation-history';

const stats = { median: null, percentile_10: null, percentile_25: null, percentile_75: null, percentile_90: null };

function data(series: ValuationHistoryResponse['series']): ValuationHistoryResponse {
    return {
        ticker: 'ASTS', currency: 'USD', adr_ratio: null, years_requested: 3, series,
        statistics: { pe: stats, ev_to_ebitda: stats, price_to_fcf: stats, price_to_revenue: stats, price_to_book: stats, ev_to_fcf: stats, ev_to_revenue: stats },
        coverage: { points: series.length, complete_valuation_points: 0, missing_by_metric: {} },
        split_basis: { rule: '', splits: [], price_basis_unknown_years: [] },
        point_in_time: { as_of: '2026-12-17', price_rule: '', fact_rule: '', restatements: '', excluded_not_public: [] },
        definitions: { price: '', fcf_per_share: '', revenue_per_share: '', pe: 'Price / EPS', ev_to_ebitda: '', price_to_fcf: '', price_to_revenue: '', price_to_book: '', ev_to_fcf: '', ev_to_revenue: '' },
    };
}

const point = (year: number, eps: number | null, pe: number | null) => ({
    year, price: 50, eps, fcf_per_share: null, revenue_per_share: null,
    pe, ev_to_ebitda: null, price_to_fcf: null, price_to_revenue: null, price_to_book: null, ev_to_fcf: null, ev_to_revenue: null, source_ids: {},
});

describe('PER histórico: motivo del N/D', () => {
    it('con BPA ≤ 0 el N/D del PER lleva su motivo visible', () => {
        render(<ValuationHistoryPanel data={data([point(2024, -1.2, null), point(2025, 0, null)])} />);
        expect(screen.getAllByText('BPA ≤ 0')).toHaveLength(2);
    });

    it('las definiciones se pintan en español, no tal cual del backend en inglés', () => {
        const { container } = render(<ValuationHistoryPanel data={data([point(2025, 2, 25)])} />);
        expect(container.textContent).toContain('Precio / BPA (BPA de la clase cotizada');
        expect(container.textContent).toContain('(precio × acciones + deuda neta) / ingresos');
        expect(container.textContent).not.toContain('Price / EPS');
        expect(container.textContent).not.toContain('net debt');
        expect(container.textContent).not.toContain('Definiciones (motor)');
    });

    it('en inglés las definiciones conservan el texto del backend', () => {
        const { container } = render(<ValuationHistoryPanel data={data([point(2025, 2, 25)])} locale="en" />);
        expect(container.textContent).toContain('Price / EPS (EPS of the listed class');
        expect(container.textContent).toContain('(price * shares + net debt) / revenue');
    });

    it('sin BPA o con PER presente no inventa motivo', () => {
        render(<ValuationHistoryPanel data={data([point(2024, null, null), point(2025, 2, 25)])} />);
        expect(screen.queryByText('BPA ≤ 0')).toBeNull();
    });
});
