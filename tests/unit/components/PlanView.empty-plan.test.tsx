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

const text = (markup: string) => markup.replace(/<[^>]*>/g, '|').replace(/\|+/g, '|');

describe('PlanView sin plan configurado', () => {
    // Medido en prod (auditoría 29-oct-2026): sin plan, las cuatro secciones
    // repetían cada una su «sin datos». La página pasa a ser UNA guía de
    // creación y el resto de secciones no se pintan (regla «nada a medias»).
    const renderEmpty = () =>
        text(renderToStaticMarkup(
            <PlanView initialPlan={null} initialContributions={[]} initialDrift={null} />,
        ));

    it('muestra una única guía de creación con su CTA', () => {
        const out = renderEmpty();
        expect(out).toContain('No hay plan de inversión configurado todavía');
        expect(out).toContain('Configurar plan');
        expect(out).toContain('Decide tu aportación mensual');
        expect(out).toContain('Reparte el objetivo');
        expect(out).toContain('reparto sugerido');
    });

    it('no pinta las secciones a medias (posiciones, desviación, aportaciones)', () => {
        const out = renderEmpty();
        expect(out).not.toContain('Posiciones del plan');
        expect(out).not.toContain('Desviación de la cartera');
        expect(out).not.toContain('Aportaciones');
        expect(out).not.toContain('Sin datos de desviación disponibles');
        expect(out).not.toContain('Todavía no has registrado aportaciones');
        expect(out).not.toContain('Objetivo y asignación');
    });

    it('sin plan pero con cartera enseña la vista previa con pesos reales', () => {
        const drift = {
            plan_exists: false, status: 'sin_plan', base_currency: 'EUR',
            portfolio_value_base: 2000, cash_base: 1000,
            current_weights: { 'ticker:AAPL': 50, 'ticker:SHORT': -25, 'asset_class:Cash': -25, Tech: 50 },
            current_weights_gross: { 'ticker:AAPL': 66.67, 'ticker:SHORT': -33.33 },
            deviations: [], suggestions: [],
        };
        const out = text(renderToStaticMarkup(
            <PlanView initialPlan={null} initialContributions={[]} initialDrift={drift} />,
        ));
        expect(out).toContain('Vista previa con tu cartera de hoy');
        expect(out).toContain('AAPL');
        expect(out).toContain('Caja');
        expect(out).toContain('sin ningún objetivo guardado');
        // Neto y bruto rotulados; corto y deuda con signo, no escondidos.
        expect(out).toContain('50,0 % neto');
        expect(out).toContain('66,7 % bruto sin caja');
        expect(out).toContain('SHORT');
        expect(out).toContain('-25,0 %');
        // El sector no se duplica en la preview: solo ticker y caja.
        expect(out).not.toContain('Tech:');
    });

    it('sin FX no rotula el subtotal como valor total ni pinta pesos de toda la cartera', () => {
        const drift = { plan_exists: false, status: 'incomplete_fx', base_currency: 'EUR',
            portfolio_value_base: 3124, current_weights: { 'ticker:TSTEU': 33.61, 'asset_class:Cash': 66.39 } };
        const out = text(renderToStaticMarkup(<PlanView initialPlan={null} initialContributions={[]} initialDrift={drift} />));
        expect(out).toContain('Subtotal valorado');
        expect(out).toContain('Faltan tipos de cambio');
        expect(out).not.toContain('Tu cartera hoy vale');
        expect(out).not.toContain('33,6 %');
        expect(out).not.toContain('Vista previa con tu cartera de hoy');
    });

    it.each(['incomplete_fx', 'ok'] as const)('Plan con objetivo y cobertura %s no confunde estimaciones parciales con desviación real', (status) => {
        const target = { kind: 'ticker', label: 'TSTEU', target_pct: 25 };
        const plan = { plan_exists: true, base_currency: 'EUR', monthly_contribution: 250, start_date: '2026-12-17', target_allocations: [target] };
        const drift = { plan_exists: true, status, base_currency: 'EUR',
            portfolio_value_base: 3124, current_weights: { 'ticker:TSTEU': 33.61, 'asset_class:Cash': 66.39 },
            deviations: [{ ...target, current_pct: 33.61, deviation_pct: 8.61, within_band: false }] };
        const out = text(renderToStaticMarkup(<PlanView initialPlan={plan} initialContributions={[]} initialDrift={drift} />));
        expect(out).toContain('TSTEU');
        expect(out).toContain('25,00 %');
        if (status === 'incomplete_fx') {
            expect(out).toContain('Subtotal valorado');
            expect(out).toContain('No disponible: faltan tipos de cambio.');
            expect(out).not.toContain('33,61 %');
            expect(out).not.toContain('8,61 %');
            expect(out).not.toContain('Dentro de la banda');
        } else {
            expect(out).not.toContain('Subtotal valorado');
            expect(out).toContain('33,61 %');
            expect(out).toContain('8,61 %');
            expect(out).toContain('Dentro de la banda');
        }
    });

    it('con plan existente sigue pintando todas las secciones', () => {
        const plan = { plan_exists: true, base_currency: 'EUR', monthly_contribution: 300, start_date: '2026-01-01', horizon_years: 25, target_allocations: [] };
        const out = text(renderToStaticMarkup(
            <PlanView initialPlan={plan} initialContributions={[]} initialDrift={null} />,
        ));
        expect(out).toContain('Objetivo y asignación');
        expect(out).toContain('Posiciones del plan');
        expect(out).toContain('Desviación de la cartera');
        expect(out).toContain('Aportaciones');
    });
});
