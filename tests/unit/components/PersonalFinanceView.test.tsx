import React from 'react';
import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { act, fireEvent, render as renderDom, screen, waitFor, within } from '@testing-library/react';

vi.mock('@/lib/actions/personal-finance.actions', () => ({
    getPersonalFinance: vi.fn(async () => ({ ok: false })),
    savePersonalFinanceSettings: vi.fn(async () => ({ ok: true })),
    createPersonalFinanceEntry: vi.fn(async () => ({ ok: true })),
    updatePersonalFinanceEntry: vi.fn(async () => ({ ok: true })),
    deletePersonalFinanceEntry: vi.fn(async () => ({ ok: true })),
}));

import { savePersonalFinanceSettings, createPersonalFinanceEntry, getPersonalFinance } from '@/lib/actions/personal-finance.actions';
import PersonalFinanceView from '@/components/plan/PersonalFinanceView';
import { LocaleProvider } from '@/lib/i18n/client';
import {
    entryPayload,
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
        pending_reviewed: true,
    },
    summary: {
        income: 3000, expenses: 1800, essential_expenses: 1200,
        nonessential_expenses: 600, savings: 1200, cushion_target: 7200,
        available_to_invest: 1500, plan_pending_current_period: 2000,
        shortfall: 500, contributions: 800, withdrawals: 100,
        capacity: { today: '2026-12-16', reviewed: true,
            week: { end: '2026-12-20', pending_expenses: 150, available: 1650 },
            month: { end: '2026-12-31', pending_expenses: 300, available: 1500 },
        },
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

    it('el déficit cuadra los flujos sin atribuir un origen', () => {
        // Gastos 1300 sobre ingresos 1000: sin la fuente de déficit los
        // destinos sumaban más que la fuente (% > 100 %).
        const data = normalizePersonalFinance({
            ...RAW,
            sankey: {
                nodes: [
                    { id: 'income', label: 'Ingresos', kind: 'income' },
                    { id: 'deficit', label: 'Del saldo previo', kind: 'deficit' },
                    { id: 'essential', label: 'Gastos esenciales', kind: 'essential_expense' },
                ],
                links: [
                    { source: 'deficit', target: 'income', value: 300 },
                    { source: 'income', target: 'essential', value: 1300 },
                ],
            },
        });
        expect(data.deficitFlow).toBe(300);
        expect(data.flows).toEqual([{ id: 'essential', label: 'Gastos esenciales', value: 1300 }]);

        // Sin sankey del backend se deriva igual del summary.
        const derived = normalizePersonalFinance({
            ...RAW,
            summary: {
                ...RAW.summary,
                income: 1000, expenses: 1300, essential_expenses: 900,
                nonessential_expenses: 400, savings: -300,
                contributions: 0, withdrawals: 0,
                net_contributions: 0, remainder: -300,
            },
            sankey: undefined,
        });
        expect(derived.deficitFlow).toBe(300);
        const total = derived.flows.reduce((sum, f) => sum + f.value, 0);
        expect(total).toBe(1000 + derived.deficitFlow);
    });
});

describe('PersonalFinanceView', () => {
    const render = () => renderToStaticMarkup(
        <PersonalFinanceView initialData={normalizePersonalFinance(RAW)} initialWindow="6m" />,
    );

    it('enseña disponible vs pendiente con UN solo aviso de falta', () => {
        const markup = render();
        const out = text(markup);
        expect(markup).toContain('aria-label="Disponible para invertir"');
        expect(out).toContain('Pendiente del periodo');
        expect(out).toContain('Colchón objetivo');
        expect(out).toContain('Margen para invertir esta semana');
        expect(out).toContain('Margen para invertir este mes');
        expect(out.match(/queda .* por debajo/g)).toHaveLength(1);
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

    it.each([
        ['es', 'Déficit del periodo (origen no identificado)', '300,00 €', '23,1 %'],
        ['en', 'Period shortfall (source unknown)', '€300.00', '23.1%'],
    ] as const)('identifica el déficit, no lo atribuye al saldo declarado (%s)', (locale, label, amount, share) => {
        const summary = {
            ...RAW.summary, income: 1000, expenses: 1300, essential_expenses: 900,
            nonessential_expenses: 400, savings: -300, contributions: 0, withdrawals: 0,
            net_contributions: 0, remainder: -300,
        };
        // El saldo declarado de hoy no demuestra cómo se financió ese periodo.
        // Un backend previo puede enviar la etiqueta errónea: la UI la ignora.
        const legacy = {
            nodes: [
                { id: 'income', label: 'Ingresos' },
                { id: 'deficit', label: 'Del saldo previo', kind: 'deficit' },
                { id: 'essential', label: 'Esenciales' },
                { id: 'nonessential', label: 'No esenciales' },
            ],
            links: [
                { source: 'deficit', target: 'income', value: 300 },
                { source: 'income', target: 'essential', value: 900 },
                { source: 'income', target: 'nonessential', value: 400 },
            ],
        };
        const renderPeriod = (sankey?: typeof legacy) => (
            <LocaleProvider locale={locale}>
                <PersonalFinanceView initialData={normalizePersonalFinance({ ...RAW, summary, sankey })} />
            </LocaleProvider>
        );
        const assertDeficitRow = () => {
            const row = screen.getByRole('rowheader', { name: label }).closest('tr')!;
            expect(within(row).getByText(amount)).toBeInTheDocument();
            expect(within(row).getByText(share)).toBeInTheDocument();
            expect(screen.queryByRole('rowheader', { name: /saldo previo|prior balance/i })).not.toBeInTheDocument();
        };
        const legacyView = renderDom(renderPeriod(legacy));
        assertDeficitRow();
        legacyView.unmount();
        renderDom(renderPeriod());
        assertDeficitRow();
    });

    it('formulario de colchón y movimientos editables', () => {
        const out = text(render());
        expect(out).toContain('Saldo fuera del bróker');
        expect(out).toContain('Gastos esenciales al mes');
        expect(out).toContain('Meses de colchón');
        expect(out).toContain('Confirmo el saldo de hoy');
        expect(out).toContain('Gastos pendientes registrados');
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
            summary: { ...RAW.summary, capacity: undefined, available_to_invest: 123456, cushion_target: null, shortfall: null },
        });
        const out = text(renderToStaticMarkup(<PersonalFinanceView initialData={data} />));
        expect(out.match(/Sin datos suficientes/g)).toHaveLength(2);
        expect(out).not.toContain('123.456');
        expect(out).not.toContain('por debajo');
    });

    it.each([
        ['es', 'Rango', 'Desde', 'Hasta', 'Aplicar', 'Cargando', 'Reintentar', 'A dónde va tu ingreso'],
        ['en', 'Range', 'From', 'To', 'Apply', 'Loading', 'Retry', 'Where your income goes'],
    ] as const)('un rango nuevo no presenta movimientos del anterior mientras carga ni si falla (%s)', async (locale, rangeLabel, fromLabel, toLabel, apply, loading, retryLabel, flows) => {
        const last = normalizePersonalFinance(RAW);
        const next = normalizePersonalFinance({ ...RAW, monthly: RAW.monthly.slice(1), entries: [{ ...RAW.entries[0], category: 'Movimiento del rango nuevo' }] });
        const request = Promise.withResolvers<Awaited<ReturnType<typeof getPersonalFinance>>>();
        vi.mocked(getPersonalFinance).mockReturnValueOnce(request.promise).mockResolvedValueOnce({ ok: true, data: next });
        renderDom(<LocaleProvider locale={locale}><PersonalFinanceView initialData={last} initialRange={{ from: '2026-07-01', to: '2026-12-17' }} /></LocaleProvider>);
        expect(screen.getByText('Nómina')).toBeVisible();
        fireEvent.click(screen.getByRole('button', { name: rangeLabel }));
        fireEvent.change(screen.getByLabelText(fromLabel), { target: { value: '2026-12-01' } });
        fireEvent.change(screen.getByLabelText(toLabel), { target: { value: '2026-12-03' } });
        fireEvent.click(screen.getByRole('button', { name: apply }));
        expect(screen.getByRole('status')).toHaveTextContent(loading);
        expect.soft(screen.queryByText('Nómina')).not.toBeInTheDocument();
        await act(async () => { request.resolve({ ok: false }); });
        const retry = await screen.findByRole('button', { name: retryLabel });
        expect(retry).toBeEnabled();
        expect.soft(screen.queryByText('Nómina')).not.toBeInTheDocument();
        expect.soft(screen.queryByRole('heading', { name: flows })).not.toBeInTheDocument();
        expect(screen.getByRole('button', { name: rangeLabel })).toHaveAttribute('aria-pressed', 'true');
        expect(screen.getByLabelText(fromLabel)).toHaveValue('2026-12-01');
        expect(screen.getByLabelText(toLabel)).toHaveValue('2026-12-03');
        fireEvent.click(retry);
        expect(await screen.findByText('Movimiento del rango nuevo')).toBeVisible();
        await waitFor(() => expect(screen.queryByText(loading, { exact: false })).not.toBeInTheDocument());
        expect(screen.queryByText('Nómina')).not.toBeInTheDocument();
        expect(vi.mocked(getPersonalFinance)).toHaveBeenLastCalledWith('2026-12-01', '2026-12-03');
    });

    it.each(['save-after-range', 'older-response-first', 'late-success', 'late-failure'] as const)('guardar y cambiar rango no vuelve al periodo anterior (%s)', async (ordering) => {
        const rangeA = { from: '2026-07-01', to: '2026-12-17' };
        const rangeB = { from: '2026-12-01', to: '2026-12-03' };
        const save = Promise.withResolvers<Awaited<ReturnType<typeof savePersonalFinanceSettings>>>();
        const first = Promise.withResolvers<Awaited<ReturnType<typeof getPersonalFinance>>>();
        const refresh = Promise.withResolvers<Awaited<ReturnType<typeof getPersonalFinance>>>();
        const get = vi.mocked(getPersonalFinance);
        get.mockClear();
        get.mockReturnValueOnce(first.promise).mockReturnValueOnce(refresh.promise);
        vi.mocked(savePersonalFinanceSettings).mockReturnValueOnce(save.promise);
        const data = (category: string) => normalizePersonalFinance({
            ...RAW,
            monthly: category === 'Movimiento de A' ? RAW.monthly : RAW.monthly.slice(1),
            entries: [{ ...RAW.entries[0], category }],
        });
        renderDom(<PersonalFinanceView initialData={data('Movimiento de A')} initialRange={rangeA} />);
        fireEvent.click(screen.getByRole('button', { name: 'Guardar' }));
        expect(savePersonalFinanceSettings).toHaveBeenCalled();
        fireEvent.click(screen.getByRole('button', { name: 'Rango' }));
        fireEvent.change(screen.getByLabelText('Desde'), { target: { value: rangeB.from } });
        fireEvent.change(screen.getByLabelText('Hasta'), { target: { value: rangeB.to } });
        fireEvent.click(screen.getByRole('button', { name: 'Aplicar' }));
        expect(get).toHaveBeenNthCalledWith(1, rangeB.from, rangeB.to);
        if (ordering === 'save-after-range') {
            await act(async () => { first.resolve({ ok: true, data: data('Movimiento de B antes de guardar') }); });
            expect(screen.getByText('Movimiento de B antes de guardar')).toBeVisible();
        }
        await act(async () => { save.resolve({ ok: true }); });
        expect.soft(get).toHaveBeenNthCalledWith(2, rangeB.from, rangeB.to);
        if (ordering === 'older-response-first') {
            await act(async () => { first.resolve({ ok: true, data: data('Movimiento de una respuesta anterior') }); });
            expect(screen.getByText('Cargando…', { exact: true })).toHaveAttribute('role', 'status');
            expect(screen.queryByText('Movimiento de una respuesta anterior')).not.toBeInTheDocument();
        }
        await act(async () => { refresh.resolve({ ok: true, data: data('Movimiento de B actualizado') }); });
        expect.soft(screen.queryByText('Movimiento de B actualizado')).toBeVisible();
        expect.soft(screen.queryByText('Cargando…')).not.toBeInTheDocument();
        if (ordering === 'late-success' || ordering === 'late-failure') {
            await act(async () => {
                first.resolve(ordering === 'late-success'
                    ? { ok: true, data: data('Movimiento de una respuesta anterior') }
                    : { ok: false });
            });
        }
        expect(screen.getByText('Movimiento de B actualizado')).toBeVisible();
        expect(screen.queryByText('Movimiento de una respuesta anterior')).not.toBeInTheDocument();
        expect(screen.queryByText(/No se pudieron cargar tus gastos/)).not.toBeInTheDocument();
        expect(screen.getByLabelText('Desde')).toHaveValue(rangeB.from);
        expect(screen.getByLabelText('Hasta')).toHaveValue(rangeB.to);
        expect(get).toHaveBeenCalledTimes(2);
    });

    it('sin datos del backend enseña error con reintento, no una pantalla vacía', () => {
        const out = text(renderToStaticMarkup(<PersonalFinanceView initialData={null} />));
        expect(out).toContain('No se pudieron cargar');
        expect(out).toContain('Reintentar');
    });
});


describe('horizontes y gastos pendientes', () => {
    it('explica qué fechas filtra el historial y marca solo los pendientes que muestra fuera del rango', () => {
        const data = normalizePersonalFinance({ ...RAW, entries: [
            ...RAW.entries,
            { ...RAW.entries[1], id: 3, category: 'Recibo en rango', pending: true },
            { ...RAW.entries[1], id: 4, category: 'Recibo fuera de rango', date: '2026-12-29', pending: true },
        ] });
        renderDom(<PersonalFinanceView initialData={data} initialRange={{ from: '2026-12-01', to: '2026-12-16' }} />);
        const range = screen.getByText(/Historial mostrado:/);
        expect(range).toHaveTextContent(/El margen semanal y mensual no cambia con este filtro/);
        expect(Array.from(range.querySelectorAll('time'), (el) => el.dateTime)).toEqual(['2026-12-01', '2026-12-16']);
        expect(within(screen.getByText('Recibo fuera de rango').closest('li')!).getByText('Fuera del rango del historial')).toBeVisible();
        expect(within(screen.getByText('Recibo en rango').closest('li')!).queryByText('Fuera del rango del historial')).not.toBeInTheDocument();
        expect(screen.getByText('1.650,00 €')).toBeVisible();
        expect(screen.getByText('1.500,00 €')).toBeVisible();
    });

    it('no confunde un resumen sin datos de margen con un saldo pendiente de revisar', () => {
        const data = normalizePersonalFinance({ ...RAW, summary: { ...RAW.summary, capacity: undefined } });
        renderDom(<PersonalFinanceView initialData={data} />);
        expect(screen.getAllByText('Sin datos suficientes')).toHaveLength(2);
        expect(screen.getByText('El resumen no incluye los datos del margen semanal y mensual.')).toBeVisible();
        expect(screen.queryByText(/Confirma el saldo de hoy y revisa/)).not.toBeInTheDocument();
    });


    it('no infiere cifras con un saldo sin revisar, aunque haya números antiguos', () => {
        const result = normalizePersonalFinance({ ...RAW, summary: { ...RAW.summary,
            capacity: { ...RAW.summary.capacity, reviewed: false } } });
        expect(result.summary.capacity?.week.available).toBeNull();
        expect(result.summary.capacity?.month.available).toBeNull();
        expect(result.summary.capacity?.week.pendingExpenses).toBe(150);
    });

    it('pide elegir colchón, permite 0 explícito y confirma la fecha del motor', async () => {
        vi.mocked(savePersonalFinanceSettings).mockClear();
        renderDom(<PersonalFinanceView initialData={normalizePersonalFinance({ ...RAW, settings: null })} />);
        const select = screen.getByLabelText('Meses de colchón');
        expect(select).toHaveValue('');
        const save = screen.getByRole('button', { name: 'Guardar' });
        fireEvent.change(screen.getByLabelText('Saldo fuera del bróker'), { target: { value: '1200' } });
        fireEvent.change(screen.getByLabelText('Gastos esenciales al mes'), { target: { value: '350' } });
        fireEvent.click(save);
        expect(savePersonalFinanceSettings).not.toHaveBeenCalled();
        fireEvent.change(select, { target: { value: '0' } });
        fireEvent.click(screen.getByLabelText('Confirmo el saldo de hoy'));
        fireEvent.click(screen.getByLabelText(/He elegido el colchón/));
        fireEvent.click(save);
        await waitFor(() => expect(savePersonalFinanceSettings).toHaveBeenCalledWith(expect.objectContaining({
            cushionMonths: 0, balanceAsOf: '2026-12-16', pendingReviewed: true,
        })));
    });

    it('marca un gasto futuro como pendiente sin alterar el tipo', async () => {
        vi.mocked(createPersonalFinanceEntry).mockClear();
        renderDom(<PersonalFinanceView initialData={normalizePersonalFinance(RAW)} />);
        fireEvent.click(screen.getByRole('button', { name: 'Añadir movimiento' }));
        const section = screen.getByRole('button', { name: 'Guardar movimiento' }).closest('form')!;
        const form = within(section);
        fireEvent.change(form.getByLabelText('Categoría'), { target: { value: 'Recibo del mes' } });
        fireEvent.change(form.getByLabelText('Importe'), { target: { value: '125' } });
        fireEvent.change(form.getByLabelText('Fecha'), { target: { value: '2026-12-29' } });
        fireEvent.click(form.getByLabelText('Aún no he pagado este gasto'));
        fireEvent.click(form.getByRole('button', { name: 'Guardar movimiento' }));
        await waitFor(() => expect(createPersonalFinanceEntry).toHaveBeenCalledWith(expect.objectContaining({
            pending: true, kind: 'expense', amount: 125, date: '2026-12-29',
        })));
        expect(entryPayload({ pending: true, kind: 'expense', amount: 125, date: '2026-12-29',
            category: 'Recibo', essential: false, note: '' })).toMatchObject({ pending: true });
    });
});


describe('historial mensual en pantallas estrechas', () => {
    it('apila cada etiqueta con su cifra sin choque ni salto de línea del importe', () => {
        const markup = renderToStaticMarkup(<PersonalFinanceView initialData={normalizePersonalFinance(RAW)} />);
        const mobile = markup.match(/<dl class="([^"]*)"/);
        expect(mobile?.[1]).toContain('grid-cols-1');
        expect(mobile?.[1]).toContain('min-[420px]:grid-cols-2');
        expect(mobile?.[1]).not.toMatch(/^grid-cols-2( |$)/);
        expect(markup).toMatch(/<dd class="[^"]*whitespace-nowrap[^"]*"/);
    });
});
