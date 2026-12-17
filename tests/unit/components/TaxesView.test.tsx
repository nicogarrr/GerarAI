import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

const { push, refresh, regen, getReport, getHoldings, getAdvisorPack, toastSuccess, showError } = vi.hoisted(() => ({
    push: vi.fn(), refresh: vi.fn(), regen: vi.fn(), getReport: vi.fn(), getHoldings: vi.fn(),
    getAdvisorPack: vi.fn(), toastSuccess: vi.fn(), showError: vi.fn(),
}));
vi.mock('next/navigation', () => ({ useRouter: () => ({ push, refresh }) }));
vi.mock('@/lib/actions/taxes.actions', () => ({
    regenerateTaxReport: regen,
    getTaxReport: getReport,
    getTaxHoldings: getHoldings,
    getTaxHarvest: vi.fn(),
    previewTaxFiling: vi.fn(),
    getTaxAdvisorPack: getAdvisorPack,
}));
vi.mock('sonner', () => ({ toast: { success: toastSuccess } }));
vi.mock('@/lib/toast', () => ({ showErrorToast: showError }));
import { LocaleProvider } from '@/lib/i18n/client';
import TaxesView from '@/components/taxes/TaxesView';

const report = {
    summary: {
        fiscal_year: 2025, base_currency: 'EUR', total_dividends_base: 1234.5, total_realized_gain_base: null,
        method: 'fifo', over_sell: ['ABC'], missing_fx: ['USD'], unattributed_tickers: ['UNATTRIBUTED:XYZ'],
        wash_sale_rule: 'es-irpf-2m', manual_review: false,
    },
    generated_at: '2026-01-02T10:00:00Z',
};

function view(props: Partial<React.ComponentProps<typeof TaxesView>> = {}) {
    return render(<TaxesView initialHoldings={[]} initialReport={report} initialThresholds720={null}
        initialFile720={null} year={2025} {...props} />);
}

function openTab(name: string) {
    fireEvent.mouseDown(screen.getByRole('tab', { name }), { button: 0 });
}

describe('TaxesView informe', () => {
    beforeEach(() => vi.clearAllMocks());

    it('importes null son N/D con la causa tras la (i), no 0 ni bloque de texto', () => {
        view();
        // La tarjeta muestra solo «N/D»; el motivo va tras la viñeta (i).
        expect(screen.getAllByText('N/D').length).toBeGreaterThan(0);
        expect(screen.queryByText(/N\/D \(ventas sin compras/)).not.toBeInTheDocument();
        expect(screen.getByRole('button', { name: /Más información: Plusvalías/ })).toBeInTheDocument();
    });

    it('formatea dividendos en EUR y el metodo FIFO, y humaniza tickers sin atribuir', () => {
        view();
        expect(document.body.textContent).toMatch(/1\.?234,50/);
        expect(screen.getByText('FIFO')).toBeInTheDocument();
        expect(screen.getByText('Sin atribuir: XYZ')).toBeInTheDocument();
        expect(screen.getByText('IRPF español: no recomprar en 2 meses')).toBeInTheDocument();
    });

    it.each([
        ['es', 'es-irpf-1y', 'Pérdidas diferidas por recompra', 'Un año antes o después de la venta'],
        ['en', 'es-irpf-1y', 'Losses deferred on repurchase', 'One year before or after the sale'],
        ['es', 'es-irpf-by-listing', 'Pérdidas diferidas por recompra', 'Ventana según el mercado del valor'],
        ['en', 'es-irpf-by-listing', 'Losses deferred on repurchase', 'Window depends on the security’s market'],
        ['es', null, 'Pérdidas diferidas por recompra', 'Pendiente de clasificar el mercado'],
        ['en', null, 'Losses deferred on repurchase', 'Market classification pending'],
    ] as const)('informe %s: %s no usa una etiqueta de dos meses ni un código técnico', (locale, rule, label, message) => {
        render(<LocaleProvider locale={locale}><TaxesView initialHoldings={[]} initialThresholds720={null}
            initialFile720={null} year={2025} initialReport={{ ...report, summary: {
                fiscal_year: 2025, base_currency: 'EUR', wash_sale_rule: rule, wash_sale_criterion: 'es_irpf_by_listing_v1',
                wash_sale_pending_classification: rule === null ? ['OTC0'] : [], total_blocked_loss_base: rule === null ? null : 200,
            } }} /></LocaleProvider>);
        expect(screen.getByText(label)).toBeInTheDocument();
        expect(screen.getByText(message)).toBeInTheDocument();
        expect(document.body.textContent).not.toMatch(/es-irpf-|es_irpf_by_listing_v1|\(2-month rule\)|\(regla de los 2 meses\)/);
    });

    it('el criterio FX de valores se etiqueta y traduce (no id en crudo)', () => {
        view({
            initialReport: {
                summary: { fiscal_year: 2025, base_currency: 'EUR', securities_fx_criterion: 'dgt_native_gain_sale_date_v1' },
                generated_at: '2026-01-02T10:00:00Z',
            },
        });
        expect(screen.getByText('Criterio FX en valores')).toBeInTheDocument();
        expect(screen.getByText(/Ganancia en divisa del valor, convertida a EUR al cambio de la fecha de venta/)).toBeInTheDocument();
        expect(document.body.textContent).not.toContain('dgt_native_gain_sale_date_v1');
    });

    it('un criterio FX desconocido cae al valor crudo sin romper la vista', () => {
        view({
            initialReport: {
                summary: { fiscal_year: 2025, base_currency: 'EUR', securities_fx_criterion: 'criterio_futuro_v2' },
                generated_at: '2026-01-02T10:00:00Z',
            },
        });
        expect(screen.getByText('Criterio FX en valores')).toBeInTheDocument();
        expect(screen.getByText('criterio_futuro_v2')).toBeInTheDocument();
    });

    it('informe sin generar (estado del GET) muestra el vacio con Regenerar, sin cifras', () => {
        view({
            initialReport: {
                summary: null, dividends: null, realized: null, misc: null,
                filing: { available: false, needs_regeneration: true },
                generated_at: null, persisted: false, state: 'not_generated',
            },
        });
        expect(screen.getByText(/Sin informe fiscal disponible/)).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /regenerar/i })).toBeInTheDocument();
        expect(document.body.textContent).not.toContain('not_generated');
    });

    it('sin informe muestra el mensaje vacio', () => {
        view({ initialReport: null });
        expect(screen.queryByText('FIFO')).not.toBeInTheDocument();
        expect(screen.queryByText(/Dividendos brutos/)).not.toBeInTheDocument();
    });

    it('cambiar el ejercicio navega al ano pedido; valor no entero se ignora', () => {
        view();
        const select = screen.getByLabelText(/ejercicio|año/i) as HTMLSelectElement;
        const option = Array.from(select.options).find((o) => o.value !== '2025')!;
        fireEvent.change(select, { target: { value: option.value } });
        expect(push).toHaveBeenCalledWith(`/taxes?year=${option.value}`);
    });

    it('regenerar recarga el informe fresco y avisa', async () => {
        regen.mockResolvedValue({});
        getReport.mockResolvedValue({ summary: { fiscal_year: 2025, total_dividends_base: 999, base_currency: 'EUR' } });
        view();
        fireEvent.click(screen.getByRole('button', { name: /regenerar/i }));
        await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith('Informe fiscal 2025 regenerado'));
        expect(regen).toHaveBeenCalledWith(2025);
        expect(document.body.textContent).toMatch(/999,00/);
    });

    it('regenerar sin informe fresco hace router.refresh', async () => {
        regen.mockResolvedValue({});
        getReport.mockRejectedValue(new Error('x'));
        view();
        fireEvent.click(screen.getByRole('button', { name: /regenerar/i }));
        await waitFor(() => expect(refresh).toHaveBeenCalled());
    });

    it('regenerar con error muestra toast de error y no de exito', async () => {
        regen.mockRejectedValue(new Error('fallo'));
        view();
        fireEvent.click(screen.getByRole('button', { name: /regenerar/i }));
        await waitFor(() => expect(showError).toHaveBeenCalled());
        expect(toastSuccess).not.toHaveBeenCalled();
    });
});

describe('TaxesView posiciones y exportacion', () => {
    beforeEach(() => vi.clearAllMocks());
    const holdings = Array.from({ length: 12 }, (_, i) => ({
        ticker: `T${String(i).padStart(2, '0')}`, quantity: 6.0572, cost_basis: 100, market_value: 120, unrealized_pnl: 20, currency: 'USD',
    }));

    it('pagina de 10 en 10', () => {
        view({ initialHoldings: holdings });
        openTab('IRPF y operaciones');
        expect(screen.getByText(/1 \/ 2 · 12 posiciones/)).toBeInTheDocument();
        expect(screen.getAllByText('T00').length).toBeGreaterThan(0);
        expect(screen.queryAllByText('T11')).toHaveLength(0);
        fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
        expect(screen.getAllByText('T11').length).toBeGreaterThan(0);
        expect(screen.getByText(/2 \/ 2/)).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Anterior' }));
        expect(screen.getAllByText('T00').length).toBeGreaterThan(0);
    });

    it('cantidades fraccionadas con coma espanola', () => {
        view({ initialHoldings: holdings.slice(0, 1) });
        openTab('IRPF y operaciones');
        expect(screen.getAllByText('6,0572').length).toBeGreaterThan(0);
        expect(screen.queryAllByText('6.0572')).toHaveLength(0);
    });

    it('sin posiciones ni informe el boton exportar esta desactivado', () => {
        view({ initialReport: null });
        openTab('IRPF y operaciones');
        expect(screen.getByRole('button', { name: /Exportar resumen/ })).toBeDisabled();
    });

    it('el CSV exportado neutraliza formulas y duplica comillas', async () => {
        let blob: Blob | null = null;
        (URL as any).createObjectURL = vi.fn((b: Blob) => { blob = b; return 'blob:x'; });
        (URL as any).revokeObjectURL = vi.fn();
        vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
        view({ initialHoldings: [{ ticker: '=HYPERLINK("x")', cost_basis: -10, currency: 'EUR' }] });
        openTab('IRPF y operaciones');
        fireEvent.click(screen.getByRole('button', { name: /Exportar resumen/ }));
        const text = await new Promise<string>((res) => { const r = new FileReader(); r.onload = () => res(r.result as string); r.readAsText(blob!); });
        expect(text.startsWith('informe_fiscal,2025')).toBe(true);
        expect(text).toContain(`"'=HYPERLINK(""x"")"`);
        expect(text).toContain('"-10"');
        expect(text).not.toContain(`"'-10"`);
        expect(toastSuccess).toHaveBeenCalledWith('Resumen fiscal 2025 exportado');
    });

    it('descarga el pack CSV para asesoría llamando a getTaxAdvisorPack', async () => {
        let blob: Blob | null = null;
        (URL as any).createObjectURL = vi.fn((b: Blob) => { blob = b; return 'blob:pack'; });
        (URL as any).revokeObjectURL = vi.fn();
        vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
        getAdvisorPack.mockResolvedValue({
            available: true,
            fiscal_year: 2025,
            filename: 'pack-asesor-2025.csv',
            encoding: 'utf-8-sig',
            media_type: 'text/csv',
            content: '\ufeffSECCION;CONCEPTO_O_TICKER\nCABECERA;ejercicio;2025\n',
            casillas_verified: true,
            casillas_basis: 'Orden HAC/277/2026 (Renta 2025)',
            disclaimer: 'Orientativo',
        });
        view();
        fireEvent.click(screen.getByRole('button', { name: /Descargar pack asesor/i }));
        await waitFor(() => expect(getAdvisorPack).toHaveBeenCalledWith(2025));
        const text = await new Promise<string>((res) => { const r = new FileReader(); r.onload = () => res(r.result as string); r.readAsText(blob!); });
        expect(text).toContain('CABECERA;ejercicio;2025');
        expect(toastSuccess).toHaveBeenCalledWith('Pack asesor 2025 descargado');
    });
});

describe('TaxesView libro de divisas', () => {
    beforeEach(() => vi.clearAllMocks());

    it('importes del libro de divisas en EUR con formato es-ES, nunca floats crudos', () => {
        view({
            initialReport: {
                summary: {
                    fiscal_year: 2025, base_currency: 'EUR',
                    currency_ledger_status: 'computed',
                    currency_ledger_gain_base: 1234.5678,
                    currency_ledger_blocked_loss_base: 12.5,
                    currency_ledger_by_currency: {
                        USD: { status: 'computed', gain_base: 1234.5678, blocked_loss_base: 12.5, unconverted: 901.17 },
                    },
                },
                generated_at: '2026-01-02T10:00:00Z',
            },
        });
        const text = document.body.textContent ?? '';
        expect(text).not.toContain('1234.5678');
        expect(text).toMatch(/1\.234,57/);
        expect(text).toMatch(/12,50/);
        expect(text).toMatch(/901,17 USD/);
    });

    it('ganancia de divisa ausente sigue mostrando «No calculado»', () => {
        view({
            initialReport: {
                summary: {
                    fiscal_year: 2025, base_currency: 'EUR',
                    currency_ledger_status: 'not_computed',
                    currency_ledger_gain_base: null,
                    currency_ledger_blocked_loss_base: null,
                },
                generated_at: '2026-01-02T10:00:00Z',
            },
        });
        expect(screen.getAllByText('No calculado').length).toBeGreaterThan(0);
    });
});

describe('TaxesView coherencia del detalle (auditoría 15-dic)', () => {
    beforeEach(() => vi.clearAllMocks());

    it('el ejercicio se pinta 2026, no 2.026 con separador de miles', () => {
        view({
            year: 2026,
            initialReport: {
                summary: { fiscal_year: 2026, base_currency: 'EUR', manual_review: false },
                generated_at: '2026-10-18T10:00:00Z', persisted: true,
            },
        });
        expect(screen.getAllByText('2026').length).toBeGreaterThanOrEqual(2);
        expect(document.body.textContent).not.toContain('2.026');
    });

    it('revisión manual del detalle cuenta lo mismo que la tarjeta (7, no «No»)', () => {
        view({
            year: 2026,
            initialReport: {
                summary: { fiscal_year: 2026, base_currency: 'EUR', manual_review: false },
                filing: {
                    double_taxation: {
                        manual_review: Array.from({ length: 7 }, (_, i) => ({ ticker: `T${i}` })),
                    },
                },
                generated_at: '2026-10-18T10:00:00Z', persisted: true,
            },
        });
        // Tarjeta de preparación y detalle: mismo texto y mismo conteo.
        expect(screen.getAllByText(/Requiere revisión \(7 puntos\)/).length).toBeGreaterThanOrEqual(2);
    });

    it('informe guardado sin fecha válida no pinta «Generado: N/D» y el N/D lleva motivo', () => {
        view({
            year: 2026,
            initialReport: {
                summary: {
                    fiscal_year: 2026, base_currency: 'EUR', manual_review: false,
                    total_realized_gain_base: null, generated_at: null,
                },
                generated_at: null, persisted: true,
            },
        });
        expect(document.body.textContent).not.toContain('Generado: N/D');
        expect(screen.getByRole('button', { name: /Más información: Plusvalías/ })).toBeInTheDocument();
    });
});
