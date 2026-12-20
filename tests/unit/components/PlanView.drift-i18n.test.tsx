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
import { LocaleProvider } from '@/lib/i18n/client';

const basePlan = { plan_exists: true, base_currency: 'EUR', monthly_contribution: 300, start_date: '2026-01-01', horizon_years: 25, target_allocations: [] };

const render = (drift: Record<string, unknown>, locale: 'es' | 'en' = 'es') =>
    renderToStaticMarkup(<LocaleProvider locale={locale}><PlanView initialPlan={basePlan} initialContributions={[]} initialDrift={drift} /></LocaleProvider>)
        .replace(/<[^>]*>/g, '|').replace(/\|+/g, '|');

const drift = {
    plan_exists: true,
    status: 'incomplete_fx',
    suggestions_blocked: true,
    base_currency: 'EUR',
    portfolio_value_base: 0,
    cash_base: 0,
    missing_fx: [
        { kind: 'position', ticker: 'AAPL', quote_currency: 'USD', base_currency: 'EUR', as_of: '2026-01-15' },
        { kind: 'cash', quote_currency: 'USD', base_currency: 'EUR', as_of: '2026-03-10' },
    ],
    current_weights: [],
    deviations: [
        { kind: 'ticker', label: 'AAPL', target_pct: 40, band_pct: 5, current_pct: 0, deviation_pct: -40, within_band: false },
        { kind: 'asset_class', label: 'Cash', target_pct: 25, band_pct: 5, current_pct: 0, deviation_pct: -25, within_band: false },
    ],
    suggestions: null,
};

describe('PlanView: missing_fx y Cash en es-ES', () => {
    it('las filas sin tipo de cambio no muestran claves ni valores en inglés', () => {
        const text = render(drift);
        expect(text).toContain('Divisa de cotización');
        expect(text).toContain('Divisa base');
        expect(text).toContain('Posición');
        expect(text).toContain('Fecha');
        expect(text).toContain('15 ene 2026');
        expect(text).not.toContain('quote currency');
        expect(text).not.toContain('base currency');
        expect(text).not.toContain('as of');
        expect(text).not.toContain('position');
    });
    it('asset_class Cash se lee «Caja», no «Cash»', () => {
        const text = render(drift);
        // Con FX incompleto las desviaciones no se pintan (serían un
        // subconjunto); la caja sin tipo se declara como «Tipo: Caja».
        expect(text).toContain('Tipo: Caja');
        expect(text).toContain('Desviaciones|No disponible: faltan tipos de cambio.');
        expect(text).not.toContain('Cash');
    });
    it('la clave asset_class:Cash de los pesos no se filtra en crudo', () => {
        const text = render({ ...drift, current_weights: { 'ticker:AAPL': 40, 'asset_class:Cash': 10 } });
        expect(text).toContain('Pesos actuales (neto: posiciones + caja/deuda)|No disponible: faltan tipos de cambio.');
        expect(text).not.toContain('asset class');
        expect(text).not.toContain('asset_class');
        expect(text).not.toContain('Cash');
    });
});

describe('PlanView: suma neta de Desviaciones visible', () => {
    it('no presenta el 100 % de un subconjunto como reconciliación con FX incompleto', () => {
        const text = render({
            ...drift,
            portfolio_value_base: 1000,
            cash_base: 300,
            current_weights: { 'ticker:MSFT': 70, 'asset_class:Cash': 30 },
        });
        expect(text).toContain('Sugerencias bloqueadas (cobertura parcial)');
        expect(text).toContain('Pesos actuales (neto: posiciones + caja/deuda)|No disponible: faltan tipos de cambio.');
        expect(text).not.toContain('Peso actual (neto)');
        expect(text).not.toContain('Suma de pesos netos');
    });

    it('posiciones más caja/deuda suman el 100 % neto y se declara', () => {
        const text = render({
            ...drift,
            status: 'ok',
            missing_fx: [],
            suggestions_blocked: false,
            current_weights: { 'ticker:AAPL': 70, 'ticker:MSFT': 40, 'asset_class:Cash': -10 },
        });
        expect(text).toContain('Suma de pesos netos (posiciones + caja/deuda)');
        expect(text).toContain('Peso actual (neto)');
    });
});

describe("PlanView: positive net capital is required to calculate weights", () => {
    it.each([
        ['es', 'Patrimonio neto cero o negativo: no se pueden calcular pesos netos', 'Cartera vacía', 'Faltan tipos de cambio'],
        ['en', 'Zero or negative equity: net weights cannot be calculated', 'Empty portfolio', 'Missing exchange rates'],
    ] as const)('distinguishes all three states (%s)', (locale, nonpositive, empty, missingFx) => {
        const text = render({ ...drift, status: 'nonpositive_equity', missing_fx: [], deviations: [] }, locale);
        expect(text).toContain(nonpositive);
        expect(text).not.toContain(empty);
        expect(text).not.toContain(missingFx);
        expect(render({ ...drift, status: 'empty_portfolio', missing_fx: [], deviations: [] }, locale)).toContain(empty);
        expect(render(drift, locale)).toContain(missingFx);
    });
});
