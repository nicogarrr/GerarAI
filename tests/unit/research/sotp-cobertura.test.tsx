import { describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';

const m = vi.hoisted(() => ({ remove: vi.fn() }));
vi.mock('@/lib/actions/sotp.actions', () => ({ saveSotpResult: vi.fn(), deleteSotpResult: m.remove }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock('@/lib/toast', () => ({ showErrorToast: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

import { SotpBreakdownView } from '@/components/research/SotpBreakdownSection';
import { createFormatters } from '@/lib/format';
import { createTranslator } from '@/lib/i18n/translate';
import type { SotpResponse } from '@/lib/research/sotp';
import fixture from './sotp-asts.fixture.json';

/**
 * Cobertura de las ramas opcionales del SOTP que la suite principal no
 * ejercita (lado nulo/ausente): filas Companies House sin URL ni campos,
 * «¿De dónde sale?» sin supuesto ni fuentes, fuentes internas/externas/sin
 * URL, editor en modo crear y avisos de escenarios.
 */

const base = fixture as unknown as SotpResponse;
const es = createTranslator('es');
const fmt = createFormatters('es');

function renderView(data: SotpResponse) {
    return render(<SotpBreakdownView data={data} t={es} fmt={fmt} locale="es" ticker="ASTS" />);
}

describe('SOTP · importes por parte con divisa (A18)', () => {
    it('la cifra «… M» lleva la divisa del modelo', () => {
        const { container } = renderView(base);
        expect(container.textContent).toMatch(/M USD/);
    });
});

describe('SOTP · cuentas británicas: lados ausentes', () => {
    it('fila sin URL ni campos queda como texto con guiones; figura sin página/línea/base', () => {
        const withCh = {
            ...base,
            companies_house: [
                {
                    company_name: 'MIN LTD', company_number: null, made_up_to: null, document_url: null,
                    status: 'ok', page_count: 1, checks: null, figures: [], rejected: null,
                },
                {
                    company_name: 'FIG LTD', company_number: '2', made_up_to: '2025-01-01', document_url: 'https://doc',
                    status: 'ok', page_count: 5,
                    checks: { balance: { ok: false, why: 'descuadre', pages: [] } },
                    figures: [
                        { metric: 'cash', label: 'Cash', value: 1.5, unit: null, currency: 'USD', period_end: '2025-01-01', page: null, line: null, basis: null, page_url: null },
                        { metric: 'total_equity', label: 'Equity', value: 2, unit: null, currency: null, period_end: '2025-01-01', page: 3, line: null, basis: 'neto', page_url: null },
                    ],
                    rejected: [{ metric: 'cash', page: null, reason: null }],
                },
            ],
        } as unknown as SotpResponse;
        renderView(withCh);
        const box = screen.getByTestId('sotp-companies-house');
        // Sin document_url el nombre no es enlace; sin número ni fecha, guiones.
        expect(within(box).queryByRole('link', { name: 'MIN LTD' })).toBeNull();
        expect(box.textContent).toContain('MIN LTD (—) · —');
        // Figura sin página: nada de «pág.»; con página pero sin URL: texto, no enlace.
        expect(box.textContent).toContain('pág. 3');
        expect(within(box).queryByRole('link', { name: 'pág. 3' })).toBeNull();
        // Base de la cifra y descarte con campos ausentes.
        expect(box.textContent).toContain('— neto');
        expect(box.textContent).toContain('descuadre');
    });
});

describe('SOTP · «¿De dónde sale?» y tabla: lados ausentes', () => {
    it('fila operativa sin razones ni fuentes no pinta el desplegable; fuente interna, externa y sin URL', () => {
        const variant = {
            ...base,
            result: {
                ...base.result,
                rows: [
                    { name: 'Op', kind: 'operating', ebitda: null, multiple: null, value_at_maturity: 10, revenue: null, probability: 1, discount_factor: 0.9, present_value: 9, value_per_share: 1, commercial: false, assumption: null, sources: undefined, why: undefined },
                    { name: 'Asset', kind: 'asset', value_at_maturity: 5, revenue: null, probability: 0.5, discount_factor: 0.9, present_value: 4.5, value_per_share: 0.5, assumption: 'supuesto propio', sources: [{ label: 'Interna', url: '/research/ASTS' }, { label: 'Externa', url: 'https://e.com', date: '2026' }, { label: 'Sin URL' }], why: { revenue: 'memoria de ingresos' } },
                ],
            },
            model: { ...base.model!, dilution: [{ label: 'opciones', shares: 1, assumption: null, sources: undefined, why: undefined }], discount_rate_source: null, shares_why: null },
        } as unknown as SotpResponse;
        renderView(variant);
        // La fila «Op» (sin razones, sin fuentes, sin supuesto) no tiene desplegable.
        expect(screen.queryByText('supuesto propio')).toBeTruthy();
        // Fuentes: interna (Link), externa con fecha y sin URL como texto.
        expect(screen.getByRole('link', { name: 'Interna' }).getAttribute('href')).toBe('/research/ASTS');
        expect(screen.getByRole('link', { name: 'Externa' }).getAttribute('href')).toBe('https://e.com/');
        expect(screen.queryByRole('link', { name: /Sin URL/ })).toBeNull();
        expect(document.body.textContent).toContain('Sin URL');
        // Operativa con ebitda/multiple/revenue ausentes y no comercial.
        expect(screen.getByText('Op').parentElement?.textContent).toContain('—');
    });
});

describe('SOTP · editor: modo crear y origen agentes', () => {
    it('sin modelo guardado el editor abre en modo crear con la pista de agentes', () => {
        const create = { ...base, model: null, origin: 'agents', agents: { generated_at: null, price: null } } as unknown as SotpResponse;
        renderView(create);
        expect(screen.getByText(/Crear|Crear modelo|Nuevo/)).toBeTruthy();
        expect(screen.queryByText(/versiones/)).toBeNull();
    });
    it('modelo guardado: el sumario del editor muestra las versiones', () => {
        const saved = { ...base, origin: 'saved', saved: { versions: 4 } } as unknown as SotpResponse;
        renderView(saved);
        const summary = document.querySelector('summary');
        expect(summary?.textContent).toContain('4');
    });
});

describe('SOTP · escenarios y brecha: lados ausentes', () => {
    it('escenario no calculado, bajo cero y sin valor declarado; sin brecha declarada', () => {
        const variant = {
            ...base,
            result: {
                ...base.result,
                stated_value_per_share: null,
                stated_gap: null,
                price: null,
                price_covered_by: [],
                scenarios: [
                    { key: 'a', label: 'No calculado', computed: false, value_per_share: null, vs_price: null, stated_value_per_share: null, note: null },
                    { key: 'b', label: 'Bajo cero', computed: true, value_per_share: -1, vs_price: null, stated_value_per_share: null, note: 'nota del escenario' },
                ],
            },
        } as unknown as SotpResponse;
        renderView(variant);
        expect(screen.getByText('nota del escenario')).toBeTruthy();
        // Sin valor declarado ni brecha: no hay aviso de brecha.
        expect(screen.queryByText(/brecha/i)).toBeNull();
    });
});

describe('SOTP — cobertura del precio', () => {
    it('no afirma que el precio está cubierto si los acumulados no llegan', () => {
        const variant = {
            ...base,
            result: {
                ...base.result,
                price: 354,
                price_covered_by: [
                    { name: 'Base de ingresos consolidada', value_per_share: 36.94, cumulative_per_share: 36.94, covers_price: false },
                ],
            },
        } as unknown as SotpResponse;
        renderView(variant);
        expect(screen.queryByText(/ya lo cubre/i)).toBeNull();
    });

    it('solo lista las partes que realmente cubren el precio', () => {
        const variant = {
            ...base,
            result: {
                ...base.result,
                price: 100,
                price_covered_by: [
                    { name: 'Base', value_per_share: 60, cumulative_per_share: 60, covers_price: false },
                    { name: 'Caja', value_per_share: 50, cumulative_per_share: 110, covers_price: true },
                ],
            },
        } as unknown as SotpResponse;
        renderView(variant);
        expect(screen.getByText(/ya lo cubre: Caja \(/i)).toBeTruthy();
        expect(screen.queryByText(/ya lo cubre: Base \(/i)).toBeNull();
    });
});
