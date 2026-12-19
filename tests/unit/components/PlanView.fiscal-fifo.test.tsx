import React from 'react';
import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';

vi.mock('@/lib/actions/plan.actions', () => ({ getPlan: vi.fn(), getPlanContributions: vi.fn(), getPlanDrift: vi.fn() }));
vi.mock('next/link', () => ({ default: ({ href, children, ...rest }: React.ComponentProps<'a'>) => <a href={href} {...rest}>{children}</a> }));
vi.mock('next/navigation', () => ({
    useRouter: () => ({ refresh() {}, push() {} }),
    usePathname: () => '/plan',
    useSearchParams: () => new URLSearchParams(),
}));

import PlanView from '@/components/plan/PlanView';

const basePlan = { plan_exists: true, base_currency: 'EUR', monthly_contribution: 300, start_date: '2026-01-01', horizon_years: 25, target_allocations: [] };

const render = (drift: Record<string, unknown>) =>
    renderToStaticMarkup(<PlanView initialPlan={basePlan} initialContributions={[]} initialDrift={drift} />)
        .replace(/<[^>]*>/g, '|').replace(/\|+/g, '|');

const driftWith = (fiscal: Record<string, unknown>) => ({
    plan_exists: true,
    status: 'ok',
    suggestions_blocked: false,
    base_currency: 'EUR',
    portfolio_value_base: 7200,
    cash_base: 0,
    missing_fx: [],
    current_weights: { 'ticker:AAA': 50 },
    deviations: [
        { kind: 'ticker', label: 'AAA', target_pct: 25, band_pct: 5, current_pct: 50, deviation_pct: 25, within_band: false },
    ],
    suggestions: [{
        kind: 'ticker', label: 'AAA', direction: 'sell', amount_base: 1800,
        detail: 'AAA está 25.0 puntos por encima del objetivo',
        fiscal_fifo: fiscal,
    }],
    underweight_gaps: [],
    next_contribution: 300,
});

describe('PlanView: coste fiscal FIFO del rebalanceo', () => {
    it('la venta muestra ganancia, coste y banda de impuesto sin claves crudas', () => {
        const text = render(driftWith({
            status: 'ok', gain_eur: 800, cost_eur: 1000, blocked_loss_eur: 0,
            tax_band_eur: { min_eur: 152, max_eur: 240 },
            repurchase_deadline: '2027-02-14',
            tickers: [{ ticker: 'AAA', lots: [{ date: '2025-01-01', quantity: 10 }] }],
        }));
        expect(text).toContain('Coste fiscal FIFO de la venta');
        expect(text).toContain('Ganancia FIFO estimada');
        expect(text).toContain('impuesto estimado entre');
        expect(text).toContain('no asesoramiento fiscal');
        expect(text).not.toContain('fiscal_fifo');
        expect(text).not.toContain('gain_eur');
        expect(text).not.toContain('tax_band_eur');
    });

    it('con mezcla de ventanas no inventa una fecha global', () => {
        const text = render(driftWith({
            status: 'ok', gain_eur: -1100, cost_eur: 2000, blocked_loss_eur: 300,
            repurchase_deadline: null,
        }));
        expect(text).toContain('Revisa la ventana de recompra de cada valor.');
        expect(text).not.toContain('No recompres valores homogéneos hasta');
        expect(text).not.toContain('regla de los dos meses');
        expect(text).toContain('Pérdida bloqueada por recompras previas');
    });

    it('con una ventana conocida presenta la fecha como inclusiva', () => {
        const text = render(driftWith({
            status: 'ok', gain_eur: -1100, cost_eur: 2000, blocked_loss_eur: 0,
            repurchase_deadline: '2027-12-19',
        }));
        expect(text).toContain('Revisa las recompras hasta el 19 dic 2027, inclusive.');
    });

    it('sin lotes fiables dice el motivo, no una cifra inventada', () => {
        const text = render(driftWith({
            status: 'sin_datos',
            reason: 'Las compras y ventas guardadas no explican la posición actual: sin lotes FIFO fiables.',
            gain_eur: null, cost_eur: null, tax_band_eur: null,
        }));
        expect(text).toContain('Sin coste fiscal fiable');
        expect(text).toContain('sin lotes FIFO fiables');
        expect(text).not.toContain('sin_datos');
    });
});
