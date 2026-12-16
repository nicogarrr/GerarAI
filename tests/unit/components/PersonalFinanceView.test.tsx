import React from 'react';
import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';

vi.mock('@/lib/actions/personal-finance.actions', () => ({
    getPersonalFinance: vi.fn(async () => ({ ok: false })),
    savePersonalFinanceSettings: vi.fn(async () => ({ ok: true })),
    createPersonalFinanceEntry: vi.fn(async () => ({ ok: true })),
    updatePersonalFinanceEntry: vi.fn(async () => ({ ok: true })),
    deletePersonalFinanceEntry: vi.fn(async () => ({ ok: true })),
}));

import PersonalFinanceView from '@/components/plan/PersonalFinanceView';
import {
    groupFlows,
    normalizePersonalFinance,
    settingsPayload,
    validateEntry,
    validateSettings,
    windowRange,
} from '@/lib/plan/personal-finance';

// Datos de prueba, nunca cifras reales precargadas.
const RAW = {
    settings: {
        outside_broker_balance: 9000,
        currency: 'EUR',
        balance_date: '2026-12-16',
        essential_monthly: 1200,
        cushion_months: 6,
    },
    summary: {
        income: 3000, expenses: 1800, essential_expenses: 1200,
        nonessential_expenses: 600, savings: 1200, cushion_target: 7200,
        available_to_invest: 1500, plan_pending_current_period: 2000,
        shortfall: 500, contributions: 800, withdrawals: 100,
        net_contributions: 700, remainder: 200, currency: 'EUR',
    },
    monthly: [
        { month: '2026-11', income: 3000, expenses: 1800, essential_expenses: 1200, nonessential_expenses: 600, savings: 1200, contributions: 800, withdrawals: 100, net: 500 },
        { month: '2026-12', income: 3000, expenses: 1700, essential_expenses: 1100, nonessential_expenses: 600, savings: 1300, contributions: 700, withdrawals: 0, net: 600 },
    ],
    sankey: {
        nodes: [
            { id: 'income', label: 'Ingresos' },
            { id: 'essential', label: 'Esenciales' },
            { id: 'nonessential', label: 'No esenciales' },
            { id: 'cushion', label: 'Colchón/ahorro' },
            { id: 'contributions', label: 'Aportaciones' },
            { id: 'remainder', label: 'Resto' },
        ],
        links: [
            { source: 'income', target: 'essential', value: 1200 },
            { source: 'income', target: 'nonessential', value: 600 },
            { source: 'income', target: 'cushion', value: 300 },
            { source: 'income', target: 'contributions', value: 700 },
            { source: 'income', target: 'remainder', value: 200 },
        ],
    },
    entries: [
        { id: 1, kind: 'income', category: 'Nómina', essential: false, date: '2026-12-01', amount: 3000, currency: 'EUR', note: '' },
        { id: 2, kind: 'expense', category: 'Vivienda', essential: true, date: '2026-12-02', amount: 900, currency: 'EUR', note: 'Alquiler' },
    ],
};

const text = (markup: string) => markup.replace(/<[^>]*>/g, '|').replace(/\|+/g, '|');

describe('personal-finance: normalización del contrato', () => {
    it('lee settings/summary/monthly/entries y los flujos sin doble conteo', () => {
        const data = normalizePersonalFinance(RAW);
        expect(data.settings.cashOutsideBroker).toBe(9000);
        expect(data.settings.cushionMonths).toBe(6);
        expect(data.summary.availableToInvest).toBe(1500);
        expect(data.summary.shortfall).toBe(500);
        expect(data.monthly).toHaveLength(2);
        expect(data.entries[0].category).toBe('Vivienda'); // orden: fecha desc
        const total = data.flows.reduce((sum, f) => sum + f.value, 0);
        expect(total).toBe(3000); // = ingresos: la inversión no se cuenta dos veces
        expect(data.flows.map((f) => f.id)).toContain('cushion');
    });

    it('sin sankey deriva los flujos del summary', () => {
        const data = normalizePersonalFinance({ ...RAW, sankey: undefined });
        const byId = Object.fromEntries(data.flows.map((f) => [f.id, f.value]));
        expect(byId.essential).toBe(1200);
        expect(byId.contributions).toBe(700);
        expect(byId.cushion).toBe(300); // ahorro 1200 − aportado 700 − resto 200
        expect(byId.remainder).toBe(200);
    });

    it('agrupa la cola pequeña en Otros', () => {
        const flows = groupFlows(
            Array.from({ length: 9 }, (_, i) => ({ id: `c${i}`, label: `c${i}`, value: 100 - i * 10 })),
        );
        expect(flows.length).toBeLessThanOrEqual(6);
        expect(flows.find((f) => f.id === 'other')?.value).toBe(50 + 40 + 30 + 20);
    });

    it('ventanas ancladas a meses naturales y año en curso', () => {
        const today = new Date(2026, 11, 16);
        expect(windowRange('1m', today)).toEqual({ from: '2026-12-01', to: '2026-12-16' });
        expect(windowRange('6m', today).from).toBe('2026-07-01');
        expect(windowRange('12m', today).from).toBe('2026-01-01');
        expect(windowRange('ytd', today).from).toBe('2026-01-01');
    });

    it('valida colchón 0–24 e importes de movimiento', () => {
        const base = {
            cashOutsideBroker: 1, essentialMonthlyExpenses: 1, cushionMonths: 6,
            balanceAsOf: '2026-12-16', currency: 'EUR',
        };
        expect(validateSettings(base)).toBeNull();
        expect(validateSettings({ ...base, cushionMonths: 25 })).toBe('cushion');
        expect(validateSettings({ ...base, cushionMonths: -1 })).toBe('cushion');
        expect(validateEntry({
            kind: 'expense', category: 'Ocio', essential: false,
            date: '2026-12-01', amount: 0, note: '',
        })).toBe('amount');
    });
    it('PUT settings lleva exactamente las cinco claves del contrato', () => {
        expect(settingsPayload({
            cashOutsideBroker: 9000, essentialMonthlyExpenses: 1200,
            cushionMonths: 6, balanceAsOf: '2026-12-16', currency: 'EUR',
        })).toEqual({
            outside_broker_balance: 9000,
            currency: 'EUR',
            balance_date: '2026-12-16',
            essential_monthly: 1200,
            cushion_months: 6,
        });
        const data = normalizePersonalFinance(RAW);
        expect(data.settings.essentialMonthlyExpenses).toBe(1200); // alias essential_monthly
        expect(data.monthly[0].contributions).toBe(700); // neto: 800 − 100
        expect(data.entries[0].currency).toBe('EUR');
    });

    it('summary/monthly null se quedan null, nunca 0, y sin Sankey parcial', () => {
        const data = normalizePersonalFinance({
            settings: null,
            summary: {
                income: null, expenses: null, essential_expenses: null,
                nonessential_expenses: null, savings: null, cushion_target: null,
                available_to_invest: null, plan_pending_current_period: null,
                shortfall: null, contributions: null, withdrawals: null,
                net_contributions: null, remainder: null, currency: 'EUR',
            },
            monthly: [{ month: '2026-12', income: null, expenses: null, savings: null, contributions: null, withdrawals: null, net: null }],
            sankey: { nodes: [{ id: 'income', label: 'Ingresos', kind: 'income' }], links: [] },
            entries: [],
        });
        expect(data.summary.income).toBeNull();
        expect(data.summary.availableToInvest).toBeNull();
        expect(data.summary.shortfall).toBeNull();
        expect(data.monthly[0].income).toBeNull();
        expect(data.flows).toEqual([]);
    });

    it('retiradas netas entran como fuente del Sankey', () => {
        const data = normalizePersonalFinance({
            ...RAW,
            sankey: {
                nodes: [
                    { id: 'income', label: 'Ingresos', kind: 'income' },
                    { id: 'withdrawals', label: 'Retiradas del bróker', kind: 'withdrawal' },
                    { id: 'essential', label: 'Gastos esenciales', kind: 'essential_expense' },
                ],
                links: [
                    { source: 'withdrawals', target: 'income', value: 400 },
                    { source: 'income', target: 'essential', value: 3400 },
                ],
            },
        });
        expect(data.withdrawalsFlow).toBe(400);
        expect(data.flows).toEqual([{ id: 'essential', label: 'Gastos esenciales', value: 3400 }]);
    });
});

describe('PersonalFinanceView', () => {
    const render = () => renderToStaticMarkup(
        <PersonalFinanceView initialData={normalizePersonalFinance(RAW)} initialWindow="6m" />,
    );

    it('enseña disponible vs pendiente con UN solo aviso de falta', () => {
        const markup = render();
        const out = text(markup);
        expect(out).toContain('Disponible para invertir');
        expect(out).toContain('Pendiente del periodo');
        expect(out).toContain('Colchón objetivo');
        expect(out.match(/Te faltan/g)).toHaveLength(1);
        expect(markup.match(/role="alert"/g)).toHaveLength(1);
    });

    it('Sankey con importes, % y tabla accesible equivalente', () => {
        const markup = render();
        const out = text(markup);
        expect(out).toContain('A dónde va tu ingreso');
        expect(out).toContain('Esenciales');
        expect(out).toContain('No esenciales');
        expect(out).toContain('Aportaciones');
        expect(out).toContain('40,0'); // 1200/3000 en la tabla
        expect(markup).toContain('<caption');
        expect(markup).toContain('scope="col"');
        expect(markup).toContain('aria-hidden="true"'); // gráfico decorativo
    });

    it('formulario de colchón y movimientos editables', () => {
        const out = text(render());
        expect(out).toContain('Saldo fuera del bróker');
        expect(out).toContain('Gastos esenciales al mes');
        expect(out).toContain('Meses de colchón');
        expect(out).toContain('Confirmo el saldo de hoy');
        expect(out).not.toContain('Gastos pendientes');
        expect(out).toContain('Guardar');
        expect(out).toContain('Nómina');
        expect(out).toContain('Vivienda');
        expect(out).toContain('Añadir movimiento');
        // Ventanas mes/3/6/12/año/rango
        for (const label of ['Mes', '3 meses', '6 meses', '12 meses', 'Este año', 'Rango']) {
            expect(out).toContain(label);
        }
    });

    it('totales null se pintan «—», no 0', () => {
        const data = normalizePersonalFinance({
            ...RAW,
            summary: { ...RAW.summary, available_to_invest: null, cushion_target: null, shortfall: null },
        });
        const out = text(renderToStaticMarkup(<PersonalFinanceView initialData={data} />));
        expect(out).toContain('Disponible para invertir|—');
        expect(out).not.toContain('Te faltan');
    });

    it('sin datos del backend enseña error con reintento, no una pantalla vacía', () => {
        const out = text(renderToStaticMarkup(<PersonalFinanceView initialData={null} />));
        expect(out).toContain('No se pudieron cargar');
        expect(out).toContain('Reintentar');
    });
});
