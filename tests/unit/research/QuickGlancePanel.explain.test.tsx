import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

// Auditoría visual 2026-12-12: la jerga del Vistazo rápido (ROIC/WACC, PER,
// BPA TTM, beta, payout, ex-dividendo, foso) se explica en la propia fila,
// visible en móvil sin hover. Mismo patrón de mocks que QuickGlancePanel.test.
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }), headers: async () => new Headers() }));
vi.mock('@/lib/research/fair-value', () => ({ getCanonicalFairValue: async () => null }));

import { QuickGlancePanel } from '@/components/research/QuickGlancePanel';
import type { ManagementCredibility } from '@/components/research/sections/ManagementCredibilitySection';
import type { AnalystTargets } from '@/lib/research/analyst-targets';
import type { ResearchLongTermModel, MoatScoreMetric } from '@/lib/actions/research.actions';

type Props = Parameters<typeof QuickGlancePanel>[0];

const props = {
    ticker: 'TEST',
    currency: 'USD',
    livePrice: 100,
    liveCurrency: 'USD',
    shareCapital: null,
    model: {
        status: 'generated',
        publishable: true,
        as_of_period: 'FY2025',
        scenarios: { base: { valuation: { value_per_share: 123.45, currency: 'EUR' }, terminal_year: { roic: 0.2 } } },
        assumptions: { wacc: { value: 0.1 } },
    } as unknown as ResearchLongTermModel,
    analysts: {
        status: 'available',
        consensus: { median: 130, mean: 150 },
        currency: 'USD',
        fetched_at: 0,
        rows: [],
    } as unknown as AnalystTargets,
    credibility: {
        ticker: 'TEST',
        score: 0.8,
        grade: 'high',
        counts: { total: 5, open: 0, met: 4, partial: 0, missed: 1 },
    } as unknown as ManagementCredibility,
    moatScore: {
        calculation_trace: { score: 7, checks_evaluable: 8, checks_total: 8 },
    } as unknown as MoatScoreMetric,
    keyStats: {
        currency: 'USD',
        fetched_at: 1793120400,
        market_cap: 1_000_000_000,
        beta: { value: 1.4 },
        ex_dividend: { date: '2026-02-10', upcoming: true },
    } as unknown as Props['keyStats'],
} as Props;

// El consenso de analistas va plegado tras «Reconciliación»; se abre el
// pliegue antes de leerlo. La base del modelo ya no va en Vistazo: la
// oficial es la de la corrida canónica en FairValueCard.
const expandReconciliation = () => {
    const details = screen.getByTestId('glance-reconciliation');
    const summary = details.querySelector('summary');
    // Sin apertura artificial: exige summary y solo click; si el pliegue no
    // abre de verdad, las aserciones siguientes fallan (comportamiento roto).
    if (!summary) throw new Error('glance-reconciliation sin summary accionable');
    fireEvent.click(summary);
    expect(details).toHaveAttribute('open');
};

describe('QuickGlancePanel: jerga explicada en la fila', () => {
    it('explica ROIC/WACC, analistas, beta, capitalización, ex-dividendo, directiva y foso sin hover', async () => {
        render(await QuickGlancePanel(props));
        // Consenso explicado dentro del pliegue, sin hover igual; sin fila
        // base del modelo compitiendo con la base canónica.
        expandReconciliation();
        expect(screen.queryByText(/no es el valor justo ni una promesa/)).toBeNull();
        expect(screen.getByText(/por encima del coste, crea valor/)).toBeVisible();
        expect(screen.getByText(/suelen llegar tarde a los cambios/)).toBeVisible();
        expect(screen.getByText(/más de 1 amplifica/)).toBeVisible();
        // Copia actual en llano: «El tamaño de la empresa en bolsa: precio por un recuento…».
        expect(screen.getByText(/El tamaño de la empresa en bolsa/)).toBeVisible();
        expect(screen.getByText(/sin derecho a ese dividendo/)).toBeVisible();
        expect(screen.getByText(/compromisos comprobados que la directiva cumplió/)).toBeVisible();
        expect(screen.getByText(/ventaja competitiva más sólida/)).toBeVisible();
    });
});
