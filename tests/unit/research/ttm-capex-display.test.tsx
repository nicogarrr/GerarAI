import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { TtmPanel } from '@/components/research/TtmPanel';
import type { ResearchTtm, ResearchTtmMetric } from '@/lib/research/ttm-display';

// Mirrors the actual TTM serialization of four official EUR outflows.
const capex: ResearchTtmMetric = {
    metric: 'capital_expenditure', value: '-480000', unit: 'EUR', basis: 'TTM',
    label: 'TTM (últimos 4 trimestres)', provenance: 'OFICIAL', period_end: '2026-12-14',
    capex_filing_sources: ['SEC'],
    fact_ids: [1, 2, 3, 4],
    quarters: ['2026-03-31', '2026-06-30', '2026-09-30', '2026-12-14']
        .map(period_end => ({ period_end, value: '-120000', reported: true, origin: '10-Q' })),
};
const response = (...metrics: ResearchTtmMetric[]): ResearchTtm => ({
    ticker: 'CAPX', as_of: '2026-12-14', formula: '', metrics,
});

describe('Finanzas · CapEx de los informes', () => {
    it('conserva valor, signo, divisa, periodo y desglose de un CapEx oficial aunque sea el único dato', () => {
        render(<TtmPanel ttm={response(capex)} />);
        expect(screen.getByText('Inversión de capital (CapEx)')).toBeVisible();
        expect(screen.getByText(/-480[.,]?000,00\s*€/)).toBeVisible();
        expect(screen.getByText(/TTM.*hasta 14\/12\/2026/)).toBeVisible();
        expect(screen.getByText(/31\/03\/2026.*14\/12\/2026/)).toBeVisible();
        expect(screen.getByText(/Cifras de los informes oficiales/)).toBeVisible();
        expect(screen.queryByText(/Sin trimestres ni ejercicios|Ingresos/)).toBeNull();
    });

    it('usa idioma, signo y periodo del respaldo FY, y conserva la marca de inferencia', () => {
        render(<TtmPanel locale="en" ttm={response({ ...capex, basis: 'FY', provenance: 'INFERIDO',
            period_end: '2025-12-31', quarters: undefined, value: -100 })} />);
        expect(screen.getByText('Capital expenditure (CapEx)')).toBeVisible();
        expect(screen.getByText('-€100.00')).toBeVisible();
        expect(screen.getByText(/FY.*2025-12-31/)).toBeVisible();
        expect(screen.getByText('estimated')).toBeVisible();
    });

    it.each([
        { capex_filing_sources: undefined }, // provider-reported is not a verified filing
        { value: 480000 }, // legacy positive amount: do not flip or present it as a cash outflow
        { value: '' },
        { unit: null },
        { basis: 'Q' },
        { period_end: null },
        { period_end: '2026-02-30' },
        { provenance: 'SIN_DATOS' },
    ] satisfies Partial<ResearchTtmMetric>[])('mantiene vacío con solo CapEx incompatible: %o', (override) => {
        render(<TtmPanel ttm={response({ ...capex, ...override })} />);
        expect(screen.getByText('Sin datos')).toBeVisible();
        expect(screen.queryByText('Inversión de capital (CapEx)')).toBeNull();
    });

    it('mantiene el mensaje vacío si realmente no hay cifras guardadas', () => {
        render(<TtmPanel ttm={response({ ...capex, value: null, basis: 'SIN_DATOS', provenance: 'SIN_DATOS' })} />);
        expect(screen.getByText(/Sin trimestres ni ejercicios/)).toBeVisible();
    });

    it('omite CapEx sin dato aun con otra partida disponible', () => {
        render(<TtmPanel ttm={response({ ...capex, metric: 'revenue', value: '1000000' },
            { ...capex, value: null, basis: 'SIN_DATOS', provenance: 'SIN_DATOS' })} />);
        expect(screen.getByText(/Ingresos/)).toBeVisible();
        expect(screen.queryByText('Inversión de capital (CapEx)')).toBeNull();
    });
});
