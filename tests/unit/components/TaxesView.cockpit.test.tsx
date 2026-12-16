import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ComponentProps } from 'react';
import { fireEvent, render, screen, within } from '@testing-library/react';

const { push, refresh, regen, getReport, getHoldings, getAdvisorPack } = vi.hoisted(() => ({
    push: vi.fn(),
    refresh: vi.fn(),
    regen: vi.fn(),
    getReport: vi.fn(),
    getHoldings: vi.fn(),
    getAdvisorPack: vi.fn(),
}));
vi.mock('next/navigation', () => ({ useRouter: () => ({ push, refresh }) }));
vi.mock('@/lib/actions/taxes.actions', () => ({
    getTaxHarvest: vi.fn(),
    regenerateTaxReport: regen,
    getTaxReport: getReport,
    getTaxHoldings: getHoldings,
    previewTaxFiling: vi.fn(),
    getTaxAdvisorPack: getAdvisorPack,
}));
vi.mock('@/lib/actions/portfolio.actions', () => ({
    importFromIBKR: vi.fn(),
    importIBKRCsv: vi.fn(),
    importIBKRXml: vi.fn(),
}));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }));
vi.mock('@/lib/toast', () => ({ showErrorToast: vi.fn() }));
import TaxesView from '@/components/taxes/TaxesView';
import { LocaleProvider } from '@/lib/i18n/client';

/**
 * Informe con >30 claves en `summary` para verificar que los campos #25–#34
 * (`inconsistent_cash_rows`, `ambiguous_cash`, `manual_review`, `zero_cost_buys`)
 * no desaparecen por el antiguo corte `maxKeys = 24`.
 */
const fullSummaryReport = {
    summary: {
        fiscal_year: 2025,
        base_currency: 'EUR',
        total_dividends_base: 850.25,
        total_withholding_base: 145.5,
        total_realized_gain_base: 2400.8,
        total_blocked_loss_base: 120.0,
        net_taxable_base: 3251.05,
        wash_sale_rule: 'es-irpf-2m',
        wash_sale_basis: 'manual-aeat-2025',
        fiscal_disclaimer: 'Informe orientativo.',
        wash_sale_window_open: ['META'],
        dividend_count: 6,
        sell_count: 2,
        over_sell: [],
        cost_unknown: [],
        cancelled_lot: [],
        method: 'fifo',
        securities_fx_criterion: 'dgt_native_gain_sale_date_v1',
        currency_ledger_criterion: 'dgt_fifo',
        currency_ledger_status: 'computed',
        currency_ledger_gain_base: 55.0,
        currency_ledger_blocked_loss_base: 0,
        currency_ledger_by_currency: { USD: { status: 'computed', gain_base: 55.0, unconverted: 0 } },
        currency_ledger_note: 'criterio por analogía, sin consulta',
        currency_ledger_reason: '',
        incomplete_fx: false,
        missing_fx: [],
        unattributed_tickers: [],
        unattributed_dividends_base: 0,
        // Campos #30–#34 (antes truncados silenciosamente por maxKeys=24):
        inconsistent_cash_rows: [
            { ticker: 'NESN.SW', date: '2025-05-12', action: 'dividend', amount: 42.1, currency: 'CHF' },
        ],
        ambiguous_cash: ['NESN.SW'],
        manual_review: true,
        zero_cost_buys: [
            { ticker: 'SPIN', date: '2025-04-02', quantity: 3, label: 'Coste 0 (regalo / spin-off): revisar' },
        ],
    },
    dividends: [
        {
            ticker: 'NESN.SW',
            currency: 'CHF',
            dividends_native: 100.0,
            dividends_base: 105.0,
            withholding_base: 36.75,
            missing_fx: false,
            ambiguous_cash: false,
        },
    ],
    realized: [
        {
            ticker: 'AAPL',
            currency: 'USD',
            sale_count: 1,
            proceeds_native: 3000.0,
            cost_native: 2000.0,
            gain_base: 920.0,
            blocked_loss_base: 0.0,
        },
    ],
    filing: {
        available: true,
        casillas: {
            available: true,
            acciones_negociadas: {
                '0328_transmision_global': 2800.0,
                '0331_adquisicion_global': 1880.0,
                '0339_suma_ganancias': 920.0,
                '0340_suma_perdidas': 0.0,
                rows: [],
            },
            dividendos: { '0029_ingresos_integros': 850.25 },
        },
        double_taxation: {
            status: 'pendiente_tme',
            spanish_withholding_base: { amount: 0 },
            manual_review: [{ ticker: 'IECO', reason: 'Irlanda va a revisión manual' }],
            countries: [],
        },
        intereses: { received: { amount_base: 0 } },
    },
    generated_at: '2026-01-15T09:00:00Z',
};

describe('TaxesView IRPF Filing Cockpit', () => {
    beforeEach(() => vi.clearAllMocks());

    it('muestra las 4 tarjetas KPI con formato tabular-nums', () => {
        render(
            <TaxesView
                initialHoldings={[]}
                initialReport={fullSummaryReport}
                initialThresholds720={null}
                initialFile720={{ available: false, reason: 'Faltan datos' }}
                year={2025}
                userId="user-1"
            />,
        );
        const kpiSection = screen.getByLabelText('Resumen de declaración');
        expect(kpiSection.textContent).toContain('Plusvalías / pérdidas realizadas');
        expect(kpiSection.textContent).toMatch(/2\.?400,80\s€/);
        expect(kpiSection.textContent).toContain('Dividendos íntegros');
        expect(kpiSection.textContent).toMatch(/850,25\s€/);
        expect(kpiSection.textContent).toContain('Retenciones totales');
        expect(kpiSection.textContent).toMatch(/145,50\s€/);
        expect(kpiSection.textContent).toContain('Base neta estimada');
        expect(kpiSection.textContent).toMatch(/3\.?251,05\s€/);
    });

    it('NO trunca campos más allá de la clave 24 (inconsistent_cash_rows, ambiguous_cash, manual_review, zero_cost_buys)', () => {
        render(
            <TaxesView
                initialHoldings={[]}
                initialReport={fullSummaryReport}
                initialThresholds720={null}
                initialFile720={null}
                year={2025}
            />,
        );
        const detailsHeading = screen.getByRole('heading', { name: 'Detalle completo del ejercicio' });
        const details = detailsHeading.parentElement!.parentElement!;
        expect(details).toHaveTextContent('Filas de caja inconsistentes');
        expect(details).toHaveTextContent('NESN.SW · 12 may 2025 · dividend · 42,10 CHF (candidato)');
        expect(details).toHaveTextContent('Tickers con caja ambigua');
        expect(details).toHaveTextContent('Revisión manual');
        expect(details).toHaveTextContent('Compras a coste 0');
        expect(details).toHaveTextContent('SPIN 2 abr 2025 · Coste 0 (regalo / spin-off): revisar');
    });

    it('muestra el checklist de preparación fiscal con badges y enlace al alcance del Modelo 720', () => {
        render(
            <TaxesView
                initialHoldings={[]}
                initialReport={fullSummaryReport}
                initialThresholds720={null}
                initialFile720={{ available: false, reason: 'Falta NIF' }}
                year={2025}
            />,
        );
        const checklist = screen.getByRole('region', { name: 'Preparación fiscal' });
        expect(within(checklist).getByText('Divisa base EUR')).toBeInTheDocument();
        expect(within(checklist).getByText('Completitud de tipos de cambio')).toBeInTheDocument();
        expect(within(checklist).getByText('Revisión manual pendiente')).toBeInTheDocument();
        // Mismo conteo que la cola del asistente: caja ambigua (1) + compra a
        // coste 0 (1) + doble imposición (1) = 3, no solo doble imposición.
        expect(within(checklist).getByText('Requiere revisión (3 puntos)')).toBeInTheDocument();
        expect(within(checklist).getByText('Caja inconsistente')).toBeInTheDocument();
        expect(within(checklist).getByText('Compras sin coste registrado')).toBeInTheDocument();
        expect(within(checklist).getByText('TME del ahorro')).toBeInTheDocument();
        expect(within(checklist).getByRole('link', { name: 'Ver alcance del chequeo' })).toHaveAttribute('href', '/taxes?year=2025&tab=modelo720');
    });

    it('expone ImportIBKRButton en /taxes cuando se recibe userId y usa bg-surface-2 en el selector', () => {
        render(
            <TaxesView
                initialHoldings={[]}
                initialReport={fullSummaryReport}
                initialThresholds720={null}
                initialFile720={null}
                year={2025}
                userId="user-1"
            />,
        );
        expect(screen.getByRole('button', { name: /Importar IBKR/i })).toBeInTheDocument();
        const select = screen.getByRole('combobox', { name: 'Ejercicio' });
        expect(select.className).toContain('bg-surface-2');
        expect(select.className).not.toContain('bg-black');
    });

    it('despliega las tablas de dividendos por valor y ganancias realizadas FIFO desde FilingSection', () => {
        render(
            <TaxesView
                initialHoldings={[]}
                initialReport={fullSummaryReport}
                initialThresholds720={null}
                initialFile720={null}
                year={2025}
            />,
        );
        fireEvent.mouseDown(screen.getByRole('tab', { name: 'IRPF y operaciones' }), { button: 0 });
        const divToggle = screen.getByRole('button', { name: /Dividendos por valor \(1\)/i });
        const realToggle = screen.getByRole('button', { name: /Ganancias realizadas FIFO \(1\)/i });
        expect(divToggle).toHaveAttribute('aria-expanded', 'false');
        expect(realToggle).toHaveAttribute('aria-expanded', 'false');

        fireEvent.click(divToggle);
        expect(divToggle).toHaveAttribute('aria-expanded', 'true');
        expect(screen.getByText('100,00 CHF')).toBeInTheDocument();
        expect(screen.getByText('36,75 €')).toBeInTheDocument();

        fireEvent.click(realToggle);
        expect(realToggle).toHaveAttribute('aria-expanded', 'true');
        const realPanel = realToggle.nextElementSibling as HTMLElement;
        expect(within(realPanel).getByText(/3\.?000,00\s*(?:US\$|\$)/)).toBeInTheDocument();
        expect(within(realPanel).getByText(/920,00\s€/)).toBeInTheDocument();
    });
});

const belowAssessedCategories = {
    categories: {
        valores: { status: 'por_debajo' },
        cuentas: { status: 'por_debajo' },
        inmuebles: { status: 'no_evaluable' },
    },
};

function modelo720Checklist(props: Partial<ComponentProps<typeof TaxesView>> = {}) {
    render(
        <TaxesView
            initialHoldings={[]}
            initialReport={fullSummaryReport}
            initialThresholds720={belowAssessedCategories}
            initialFile720={null}
            year={2025}
            {...props}
        />,
    );
    const checklist = screen.getByRole('region', { name: 'Preparación fiscal' });
    const label = within(checklist).getByText(/Modelo 720/);
    const row = label.closest('li')!;
    return { row, target: within(row) };
}

it.each([null, { available: false, reason: 'falta perfil de exportación' }])(
    'no extiende valores y cuentas bajo el umbral a los inmuebles (fichero %j)',
    (initialFile720) => {
        const { row, target } = modelo720Checklist({ initialFile720 });
        expect(row).not.toHaveTextContent('Sin avisos');
        expect(row).not.toHaveTextContent('Sin categorías sobre');
        expect(row).toHaveTextContent('Valores y cuentas bajo el umbral del chequeo. Inmuebles no evaluados.');
        expect(target.getByRole('link', { name: 'Ver alcance del chequeo' })).toHaveAttribute('href', '/taxes?year=2025&tab=modelo720');
    },
);

it('un borrador descargable no convierte el 720 en un chequeo completo', () => {
    const { row } = modelo720Checklist({
        initialFile720: { available: true, content: 'prueba de fichero, no datos reales' },
    });
    expect(row).toHaveTextContent('Borrador solo de valores. Inmuebles no evaluados.');
    expect(row).toHaveTextContent('Revisar');
    expect(row).not.toHaveTextContent('Sin avisos');
});

it('si falla la lectura del chequeo no muestra un OK aunque haya un borrador', () => {
    const { row } = modelo720Checklist({
        initialThresholds720: null,
        initialThresholds720Unavailable: true,
        initialFile720: { available: true, content: 'borrador sintético' },
    });
    expect(row).toHaveTextContent('El chequeo 720 no está disponible');
    expect(row).not.toHaveTextContent('Sin avisos');
});

it('los metadatos de un fichero sin contenido no anuncian un borrador disponible', () => {
    const { row } = modelo720Checklist({
        initialThresholds720: { categories: { valores: { status: 'desconocido' } } },
        initialFile720: { available: true, detail_records: 1 },
    });
    expect(row).toHaveTextContent('El chequeo se limita a valores y cuentas. Inmuebles no evaluados.');
    expect(row).not.toHaveTextContent('Borrador');
    expect(row).not.toHaveTextContent('Sin avisos');
});


it('discloses the same limited scope in English', async () => {
    render(
        <LocaleProvider locale="en">
            <TaxesView
                initialHoldings={[]}
                initialReport={fullSummaryReport}
                initialThresholds720={belowAssessedCategories}
                initialFile720={null}
                year={2025}
            />
        </LocaleProvider>,
    );
    const checklist = await screen.findByRole('region', { name: 'Filing readiness' });
    const row = within(checklist).getByText('Modelo 720 coverage').closest('li')!;
    expect(row).toHaveTextContent('Securities and accounts are below the check threshold. Property is not assessed.');
    expect(row).not.toHaveTextContent('No warnings');
    expect(within(row).getByRole('link', { name: 'View check coverage' })).toHaveAttribute('href', '/taxes?year=2025&tab=modelo720');
});
