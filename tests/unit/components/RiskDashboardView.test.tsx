import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const getRiskDashboard = vi.fn();
vi.mock('@/lib/actions/risk.actions', () => ({
    getRiskDashboard: () => getRiskDashboard(),
}));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import RiskDashboardView from '@/components/risk/RiskDashboardView';
import { LocaleProvider } from '@/lib/i18n/client';

const base = {
    status: 'ok',
    base_currency: 'EUR',
    total_value: 10000,
    equity_value: 9000,
    top_1_weight: 0.25,
    top_5_weight: 0.8,
    weight_basis: 'gross_equity',
    cash: { EUR: 1000, USD: -50 },
    sector_exposure: { Technology: 0.45, Healthcare: 0.2 },
    factor_exposure: { growth: 0.5 },
    positions: [
        { ticker: 'asts', name: 'AST SpaceMobile', sector: 'Technology', market_value: 2500, weight: 0.25 },
        { ticker: ' ', name: 'Sin ticker', sector: null, market_value: null, weight: null },
    ],
    alerts: [
        { ticker: 'ASTS', severity: 'high', message: 'ASTS pesa 25 %', threshold: 0.2 },
        { ticker: 'PRE', severity: 'medium', message: 'PRE pre-FCF', threshold: 0.1 },
        { message: 'Caja USD negativa', severity: 'high', threshold: 0 },
        { ticker: 'X', message: 'Otra', severity: 'low', threshold: 0.5 },
    ],
};

describe('RiskDashboardView: divisa base no declarada', () => {
    it.each(['', undefined, 'unknown'])('no inventa euros para importes sin divisa base (%s)', (currency) => {
        render(<RiskDashboardView initialDashboard={{
            ...base,
            base_currency: currency,
            cash: { '': 183 },
            cash_native: { USD: 90 },
            cash_assets_base: 173,
            margin_debt_base: 139,
            gross_exposure_pct_net: 1.1,
            debt_pct_net: 0.1,
            margin: { debt: 139 },
            scenarios: [{ shock_pct: -0.2, net_after: 728, net_change_pct: -0.1 }],
        }} />);
        const scenarios = screen.getByTestId('risk-net-scenarios');
        expect(scenarios).not.toHaveTextContent(/728|€/);
        expect(scenarios).toHaveTextContent(/N\/D/);
        const row = screen.getByRole('row', { name: /ASTS/i });
        expect(row).not.toHaveTextContent(/2[.\s]?500|€/);
        expect(row).toHaveTextContent(/N\/D/);
        expect(screen.getByText(/90.*US\$/)).toBeInTheDocument();
    });
});

describe('RiskDashboardView: valoración en suspenso', () => {
    it('etiqueta y estado en es-ES, con ticker, motivo y fecha', () => {
        render(<RiskDashboardView initialDashboard={{
            ...base,
            status: 'incomplete_valuation',
            valuation_hold: [{ ticker: 'KRKNF', reason: 'precio dudoso', effective_date: '2026-09-01' }],
        }} />);
        expect(screen.getByText('Valoración en suspenso')).toBeInTheDocument();
        expect(screen.getByText(/KRKNF: precio dudoso/)).toBeInTheDocument();
        expect(screen.getByText(/1 sept 2026/)).toBeInTheDocument();
        expect(screen.getByText('Incompleto: valoración en suspenso')).toBeInTheDocument();
        expect(screen.queryByText(/Valuation hold/i)).not.toBeInTheDocument();
        expect(screen.queryByText('incomplete_valuation')).not.toBeInTheDocument();
    });
    it('sin filas en suspenso no pinta la fila (como missing_fx)', () => {
        render(<RiskDashboardView initialDashboard={{ ...base, valuation_hold: [] }} />);
        expect(screen.queryByText('Valoración en suspenso')).not.toBeInTheDocument();
    });
});

describe('Exposición por posición: cartera vacía frente a cálculo parcial', () => {
    const empty = { status: 'ok', total_value: 0, equity_value: 0, positions: [], alerts: [] };
    const missing = { status: 'incomplete_fx', missing_fx: [{ kind: 'position', ticker: 'DEMO' }] };
    const held = { status: 'incomplete_valuation', valuation_hold: [{ ticker: 'TEST', reason: 'precio pendiente' }] };

    it.each([
        [missing, 'Incompleto: faltan tipos de cambio'],
        [held, 'Incompleto: valoración en suspenso'],
    ] as const)('no invita a registrar otra compra si se excluyeron posiciones: %s', (partial, reason) => {
        render(<RiskDashboardView initialDashboard={{ ...empty, ...partial }} />);
        expect(screen.queryByText(/Aún no tienes posiciones/)).not.toBeInTheDocument();
        expect(screen.queryByRole('link', { name: 'Añadir inversión' })).not.toBeInTheDocument();
        const status = screen.getByRole('status');
        expect(status).toHaveTextContent('Sin posiciones con exposición calculada.');
        expect(status).toHaveTextContent(reason);
        expect(screen.getByRole('link', { name: /Ver cartera/ })).toHaveAttribute('href', '/portfolio');
    });

    it('solo ofrece la primera compra con una respuesta completa, dos ceros y una lista vacía explícita', () => {
        const { rerender } = render(<RiskDashboardView initialDashboard={empty} />);
        for (const patch of [
            { status: 'insufficient_data' }, { status: undefined }, { equity_value: null },
            { total_value: '' }, { positions: undefined }, { positions: [null] },
            { missing_fx: missing.missing_fx }, { valuation_hold: held.valuation_hold },
        ]) {
            rerender(<RiskDashboardView initialDashboard={{ ...empty, ...patch }} />);
            expect(screen.queryByRole('link', { name: 'Añadir inversión' })).not.toBeInTheDocument();
        }
    });
});

describe('RiskDashboardView', () => {
    it('muestra resumen formateado en español y posiciones enlazadas', () => {
        render(<RiskDashboardView initialDashboard={base} />);
        expect(screen.getByText('Valor total')).toBeInTheDocument();
        expect(screen.getByText(/Valor bruto de las posiciones/)).toBeInTheDocument();
        expect(screen.getByText('Exposición por sector')).toBeInTheDocument();
        expect(screen.getByText(/Tecnología 45,0/)).toBeInTheDocument();
        expect(screen.getByText('Completos')).toBeInTheDocument();
        const links = screen.getAllByRole('link', { name: 'asts' });
        expect(links[0]).toHaveAttribute('href', '/research/ASTS');
        expect(screen.getByRole('link', { name: /Ver cartera/ })).toHaveAttribute('href', '/portfolio');
        // sin valor ni peso: N/D, nunca inventado
        expect(screen.getAllByText('N/D').length).toBeGreaterThan(0);
    });

    it('explica cada umbral de alerta', () => {
        render(<RiskDashboardView initialDashboard={base} />);
        expect(screen.getByText(/Umbral 20% del valor/)).toBeInTheDocument();
        expect(screen.getByText(/pre-FCF \(todavía/)).toBeInTheDocument();
        expect(screen.getByText(/saldo deudor/)).toBeInTheDocument();
        expect(screen.getByText(/Alerta disparada al superar/)).toBeInTheDocument();
    });

    it('sin alertas distingue estado ok de cobertura incompleta', () => {
        const { rerender } = render(<RiskDashboardView initialDashboard={{ ...base, alerts: [] }} />);
        expect(screen.getByText(/Sin alertas de concentración o liquidez/)).toBeInTheDocument();
        rerender(<RiskDashboardView initialDashboard={{ ...base, status: 'incomplete_fx', alerts: [] }} />);
        expect(screen.getByText(/no permite descartar alertas/)).toBeInTheDocument();
        expect(screen.getByText('Incompleto: faltan tipos de cambio')).toBeInTheDocument();
    });

    it('cartera nueva (valor 0, sin posiciones): ofrece «Añadir inversión» en vez de un callejón sin salida', () => {
        render(<RiskDashboardView initialDashboard={{ ...base, total_value: 0, equity_value: 0, cash: {}, positions: [], alerts: [] }} />);
        expect(screen.getByText(/Aún no tienes posiciones/)).toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'Añadir inversión' })).toHaveAttribute('href', '/portfolio?anadir=1');
        expect(screen.queryByText('Sin posiciones con exposición calculada.')).not.toBeInTheDocument();
    });

    it('dashboard nulo muestra estados vacíos', () => {
        render(<RiskDashboardView initialDashboard={null} />);
        expect(screen.getByText(/No hay métricas de riesgo disponibles/)).toBeInTheDocument();
        expect(screen.getByText('Sin posiciones con exposición calculada.')).toBeInTheDocument();
        expect(screen.getByText(/No hay alertas en los datos disponibles/)).toBeInTheDocument();
    });

    it('humaniza campos de FX, caja y fechas', () => {
        render(
            <RiskDashboardView
                initialDashboard={{
                    status: 'insufficient_data',
                    base_currency: 'EUR',
                    total_value: null,
                    equity_value: undefined,
                    top_1_weight: 'x',
                    weight_basis: 'with_cash',
                    cash_assets_base: 100,
                    margin_debt_base: 'n',
                    cash: {},
                    cash_native: 'raw',
                    sector_exposure: {},
                    factor_exposure: { a: 'x' },
                    missing_fx: [{ ticker: 'AAA' }, { quote_currency: 'GBP' }, { x: 1 }, 'JPY'],
                    cash_as_of: '2026-10-01',
                    fx_rates: [
                        { scope: 'cash', currency: 'USD', rate: 0.9, as_of: '2026-10-01' },
                        { scope: 'pos', currency: 'GBP', rate: 1.1, as_of: 5 },
                        'mal',
                    ],
                    valuation_dates_differ: true,
                    data_as_of: '2026-10-02T10:00:00Z',
                    provenance: { source: 'CavaAI Postgres', fetched_at: '2026-10-02T10:00:00Z' },
                    flag: true,
                    other_flag: false,
                    some_key: 'valor',
                    trace: 'oculto',
                    positions: [],
                    alerts: [],
                }}
            />,
        );
        expect(screen.getAllByText('N/D (faltan tipos de cambio)')).toHaveLength(2);
        expect(screen.getByText('Datos insuficientes')).toBeInTheDocument();
        expect(screen.getByText('Total con caja')).toBeInTheDocument();
        expect(screen.getByText('Sin saldos')).toBeInTheDocument();
        expect(screen.getByText('Sin datos')).toBeInTheDocument();
        expect(screen.getByText('AAA, GBP, ?, JPY')).toBeInTheDocument();
        expect(screen.getByText(/Caja: 1 USD = 0,9000 EUR/)).toBeInTheDocument();
        expect(screen.getByText(/Posiciones: 1 GBP = 1,1000 EUR/)).toBeInTheDocument();
        expect(screen.getByText(/Posiciones y caja a fechas distintas/)).toBeInTheDocument();
        // La procedencia ya no se pinta como etiqueta de fuente (2026-10-31).
        expect(screen.queryByText(/Base de datos de GerarAI/)).not.toBeInTheDocument();
        expect(screen.queryByText(/Procedencia/)).not.toBeInTheDocument();
        expect(screen.getByText('Sí')).toBeInTheDocument();
        expect(screen.getByText('No')).toBeInTheDocument();
        expect(screen.getByText('Some key')).toBeInTheDocument();
        expect(screen.queryByText('oculto')).not.toBeInTheDocument();
    });

    it('provenance no se pinta como etiqueta de fuente (decisión de producto 2026-10-31)', () => {
        render(<RiskDashboardView initialDashboard={{ provenance: { source: 'CavaAI Postgres', fetched_at: '2026-10-30T10:00:00Z' }, data_as_of: null, cash_as_of: '' }} />);
        expect(screen.queryByText(/Fuente/)).not.toBeInTheDocument();
        expect(screen.queryByText(/provenance/)).not.toBeInTheDocument();
        const r = render(<RiskDashboardView initialDashboard={{ provenance: 'x', status: 'zzz' }} />);
        expect(r.container.textContent).toContain('zzz');
    });

    it('Refrescar vuelve a pedir el dashboard y actualiza tablas', async () => {
        getRiskDashboard.mockResolvedValueOnce({
            ...base,
            total_value: 12345,
            positions: [{ ticker: 'NEW', name: 'Nueva', sector: 'Healthcare', market_value: '100', weight: 0.5 }],
            alerts: [],
        });
        render(<RiskDashboardView initialDashboard={base} />);
        fireEvent.click(screen.getByRole('button', { name: /Refrescar/ }));
        await waitFor(() => expect(screen.getAllByRole('link', { name: 'NEW' }).length).toBeGreaterThan(0));
        expect(getRiskDashboard).toHaveBeenCalledTimes(1);
        expect(screen.getAllByText('Salud').length).toBeGreaterThan(0);
    });

    it('valor no numérico de posición es N/D', () => {
        render(
            <RiskDashboardView
                initialDashboard={{ positions: [{ name: 'Z', as_of: '1', market_value: 'abc', sector: 'Raro', weight: 0.1 }] }}
            />,
        );
        const rows = screen.getAllByRole('row');
        expect(within(rows[1]).getAllByText('N/D').length).toBeGreaterThan(0);
        expect(within(rows[1]).getByText('Raro')).toBeInTheDocument();
    });
});


it('separa integridad del cálculo y alertas, prioriza alertas y usa la base real de pesos', () => {
    const { rerender } = render(<RiskDashboardView initialDashboard={base} />);
    const alertHeading = screen.getByText('Alertas de concentración y liquidez');
    const dataHeading = screen.getByText('Exposiciones de cartera');
    expect(alertHeading.compareDocumentPosition(dataHeading) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByText(/2 alertas altas/)).toBeInTheDocument();
    expect(screen.getByText('Datos del cálculo')).toBeInTheDocument();
    expect(screen.queryByText('Correcto')).not.toBeInTheDocument();
    expect(screen.getAllByText('Peso (valor bruto)')).toHaveLength(3);
    expect(screen.queryByText('Peso (con caja)')).not.toBeInTheDocument();
    rerender(<RiskDashboardView initialDashboard={{ ...base, weight_basis: 'total_with_cash' }} />);
    expect(screen.getAllByText('Peso (con caja)')).toHaveLength(3);
    rerender(<RiskDashboardView initialDashboard={{ ...base, weight_basis: null }} />);
    expect(screen.getAllByText('Peso (base no disponible)')).toHaveLength(3);
});

it('al refrescar cambia la acción y explica ambas exclusiones sin perder el foco del botón', async () => {
    const empty = { status: 'ok', total_value: 0, equity_value: 0, positions: [], alerts: [] };
    getRiskDashboard.mockResolvedValueOnce({
        ...empty, status: 'incomplete_fx', missing_fx: [{ kind: 'position', ticker: 'A' }],
        valuation_hold: [{ ticker: 'B', reason: 'precio pendiente' }],
    }).mockResolvedValueOnce(empty);
    render(<RiskDashboardView initialDashboard={empty} />);
    const refresh = screen.getByRole('button', { name: /Refrescar/ });
    refresh.focus();
    fireEvent.click(refresh);
    const status = await screen.findByRole('status');
    expect(status).toHaveTextContent('faltan tipos de cambio');
    expect(status).toHaveTextContent('valoración en suspenso');
    expect(screen.queryByRole('link', { name: 'Añadir inversión' })).not.toBeInTheDocument();
    expect(refresh).toHaveFocus();
    fireEvent.click(refresh);
    expect(await screen.findByRole('link', { name: 'Añadir inversión' })).toHaveAttribute('href', '/portfolio?anadir=1');
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
});

describe('Riesgo sobre el patrimonio neto', () => {
    it.each([
        ['es', 'Caída que anula el patrimonio neto', /umbral teórico de caída uniforme que anularía tu patrimonio neto es inferior al 0,01\s?%/, 'Mayor que -0,01 % y menor que 0 %', '-0,01 %', '0,0 %', 'N/D'],
        ['en', 'Fall that wipes out net worth', /theoretical threshold for a uniform fall that would wipe out your net worth is below 0\.01%/, 'Above -0.01% and below 0%', '-0.01%', '0.0%', 'N/A'],
    ] as const)('distingue umbral diminuto, cero y ausencia en frase y tabla (%s)', (locale, label, sentence, bound, exactFloor, zero, na) => {
        const view = (wipeout: number | null) => <LocaleProvider locale={locale}><RiskDashboardView initialDashboard={{
            ...base, total_value: 1, equity_value: 100_000, gross_exposure_pct_net: 100_000,
            wipeout_shock_pct: wipeout,
            scenarios: [{ shock_pct: -0.2, delta_value: -20_000, net_after: -19_999, net_change_pct: -20_000 }],
            margin: { debt: 99_999 },
        }} /></LocaleProvider>;
        const { rerender } = render(view(-1 / 100_000));
        const row = () => screen.getByText(label, { exact: true }).parentElement!;
        const card = () => screen.getByTestId('risk-net-scenarios');
        expect.soft(card()).toHaveTextContent(sentence);
        expect.soft(within(row()).getByText(bound, { exact: true })).toBeVisible();
        expect(within(card()).getByText(locale === 'es' ? /^Distancia a la llamada de margen.*N\/D/ : /^Distance to a margin call.*N\/A/)).toBeVisible();
        rerender(view(-0.0001));
        expect(within(row()).getByText(exactFloor, { exact: true })).toBeVisible();
        expect(card()).toHaveTextContent(locale === 'es' ? /caída uniforme del 0,01\s?%/ : /A uniform 0\.01% fall/);
        rerender(view(0));
        expect(within(row()).getByText(zero, { exact: true })).toBeVisible();
        expect(card()).toHaveTextContent(locale === 'es' ? /caída uniforme del 0\s?%/ : /A uniform 0\s?% fall/);
        rerender(view(null));
        expect(within(row()).getByText(na, { exact: true })).toBeVisible();
        expect(card()).not.toHaveTextContent(locale === 'es' ? /caída uniforme del|umbral teórico/ : /A uniform .* fall|theoretical threshold/);
    });

    it('escenarios −20/−40, exposición sobre neto y un solo N/D de margen', () => {
        render(<RiskDashboardView initialDashboard={{
            ...base,
            total_value: 1000,
            equity_value: 1730,
            gross_exposure_pct_net: 1.73,
            debt_pct_net: 0.73,
            top_1_weight_net: 1.06,
            wipeout_shock_pct: -1000 / 1730,
            scenarios: [
                { shock_pct: -0.2, delta_value: -346, net_after: 654, net_change_pct: -0.346 },
                { shock_pct: -0.4, delta_value: -692, net_after: 308, net_change_pct: -0.692 },
            ],
            margin: {
                debt: 730,
                debt_pct_net: 0.73,
                maintenance_requirement: null,
                distance_to_margin_call_pct: null,
                interest_rate_annual: null,
                annual_cost_estimate: null,
                unavailable_reason: 'no_broker_maintenance_or_rate_data',
            },
            positions: [
                { ticker: 'ASTS', name: 'AST SpaceMobile', sector: 'Technology', market_value: 1060, weight: 0.612, weight_net: 1.06 },
            ],
        }} />);
        expect(screen.getByText('Riesgo sobre tu patrimonio neto')).toBeInTheDocument();
        expect(screen.getByTestId('risk-net-scenarios')).toHaveTextContent(/654/);
        // «caen»/«caída del» ya llevan el signo en la copy: magnitud sola,
        // nunca «caen -20 %» ni «caída uniforme del -58 %».
        expect(screen.getByTestId('risk-net-scenarios')).toHaveTextContent(/caen 20\s?%/);
        expect(screen.getByTestId('risk-net-scenarios')).not.toHaveTextContent(/caen -20/);
        expect(screen.getByTestId('risk-net-scenarios')).toHaveTextContent(/caída uniforme del 58\s?%/);
        expect(screen.getByTestId('risk-net-scenarios')).not.toHaveTextContent(/del -58/);
        expect(screen.getByTestId('risk-net-scenarios')).toHaveTextContent(/308/);
        expect(screen.getByText(/Distancia a la llamada de margen.*N\/D/)).toBeInTheDocument();
        // El peso bruto va con su peso sobre el neto al lado.
        expect(screen.getAllByText(/106,0 % del patrimonio neto/).length).toBeGreaterThan(0);
        // Nada de JSON crudo de escenarios/margen en el resumen.
        expect(screen.queryByText(/no_broker_maintenance_or_rate_data/)).not.toBeInTheDocument();
        expect(screen.queryByText(/Scenarios|Margin/)).not.toBeInTheDocument();
    });
});


describe('refresco automático y manual de exposiciones', () => {
    it('identifica una lectura fallida sin borrar la última posición y se recupera', async () => {
        vi.useFakeTimers();
        const visible = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible');
        try {
            getRiskDashboard.mockReset().mockRejectedValueOnce(new Error('fetch failed'))
                .mockResolvedValueOnce({ ...base, positions: [] });
            render(<RiskDashboardView initialDashboard={{ ...base, data_as_of: '2026-12-09T10:30:00Z' }} autoRefreshMinutes={1} />);
            await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
            expect(screen.getByTestId('risk-refresh-failed')).toHaveTextContent(/no ha podido completar la consulta.*9 dic.*2026/i);
            expect(screen.getAllByText(/AST SpaceMobile/).length).toBeGreaterThan(0);
            await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Refrescar/ })); });
            expect(screen.queryByTestId('risk-refresh-failed')).not.toBeInTheDocument();
            expect(screen.queryByText(/AST SpaceMobile/)).not.toBeInTheDocument();
            expect(getRiskDashboard).toHaveBeenCalledTimes(2);
        } finally {
            visible.mockRestore();
            vi.useRealTimers();
        }
    });

    it('comparte la lectura en curso entre el botón y la actualización programada', async () => {
        vi.useFakeTimers();
        const visible = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible');
        try {
            let complete: (value: typeof base) => void = () => { throw new Error('no hay lectura en curso'); };
            getRiskDashboard.mockReset().mockImplementation(() => new Promise<typeof base>((resolve) => { complete = resolve; }));
            render(<RiskDashboardView initialDashboard={base} autoRefreshMinutes={1} />);
            await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
            fireEvent.click(screen.getByRole('button', { name: /Refrescar/ }));
            expect(getRiskDashboard).toHaveBeenCalledOnce();
            await act(async () => complete({ ...base, positions: [] }));
            expect(screen.queryByText(/AST SpaceMobile/)).not.toBeInTheDocument();
        } finally {
            visible.mockRestore();
            vi.useRealTimers();
        }
    });

    it.each(['success', 'failure'] as const)('ignora el %s de una lectura que empezó antes de la revalidación', async (outcome) => {
        let complete: (value: typeof base) => void = () => { throw new Error('no hay lectura pendiente'); };
        let fail: (error: Error) => void = () => { throw new Error('no hay lectura pendiente'); };
        getRiskDashboard.mockReset().mockImplementationOnce(() => new Promise<typeof base>((resolve, reject) => {
            complete = resolve;
            fail = reject;
        }));
        const { rerender } = render(<RiskDashboardView initialDashboard={base} />);
        fireEvent.click(screen.getByRole('button', { name: /Refrescar/ }));
        expect(getRiskDashboard).toHaveBeenCalledOnce();
        const revised = { ...base, positions: [], total_value: 23000, equity_value: 1600 };
        rerender(<RiskDashboardView initialDashboard={revised} />);
        const summary = screen.getByRole('heading', { name: 'Exposiciones de cartera' }).closest('.surface-card') as HTMLElement;
        expect(within(summary).getByText(/23[.\s]000/)).toBeInTheDocument();
        await act(async () => { if (outcome === 'success') complete(base); else fail(new Error('fetch failed')); });
        expect(screen.queryAllByText(/AST SpaceMobile/)).toHaveLength(0);
        expect(screen.queryByTestId('risk-refresh-failed')).not.toBeInTheDocument();
        // RecordDetail receives the refresh result as well as the props; it
        // must retain the new summary rather than returning null to clear it.
        expect(within(summary).getByText(/23[.\s]000/)).toBeInTheDocument();
        expect(within(summary).queryByText(/10[.\s]000/)).not.toBeInTheDocument();
    });
});
