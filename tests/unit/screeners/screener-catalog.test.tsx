import { readFileSync } from 'node:fs';
import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const toastMock = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: toastMock.success, error: toastMock.error } }));
vi.mock('@/lib/toast', () => ({ showErrorToast: vi.fn() }));
vi.mock('react-dom', async (original) => ({ ...(await original<typeof import('react-dom')>()), useFormStatus: () => ({ pending: false }) }));
vi.mock('@/lib/actions/research-tools.actions', () => ({ createSavedScreenResult: vi.fn(async () => ({ ok: true })) }));

import { createSavedScreenResult } from '@/lib/actions/research-tools.actions';

import { SaveFilterForm } from '@/components/screeners/SaveFilterForm';
import { LocaleProvider } from '@/lib/i18n/client';
import en from '@/lib/i18n/messages/en/screener.json';
import es from '@/lib/i18n/messages/es/screener.json';
import { SCREENER_CATALOG_KEYS, screenerCatalogHref, visibleCatalogKeys } from '@/lib/screener-catalog';
import { buildMetricOptions } from '@/lib/screener-metrics';
import { SCREENER_PRESETS } from '@/lib/screener-presets';

describe('catálogo canónico de 20 métricas', () => {
    it('tiene 20 claves únicas y todas están en el catálogo del motor', () => {
        expect(SCREENER_CATALOG_KEYS).toHaveLength(20);
        expect(new Set(SCREENER_CATALOG_KEYS).size).toBe(20);
        const known = new Set(buildMetricOptions(undefined).map((o) => o.key));
        for (const key of SCREENER_CATALOG_KEYS) expect(known.has(key), key).toBe(true);
    });

    it('cubre todas las métricas de los presets', () => {
        for (const p of SCREENER_PRESETS) expect(SCREENER_CATALOG_KEYS).toContain(p.left);
    });

    it('solo muestra las métricas con cobertura y conserva el orden del catálogo', () => {
        expect(visibleCatalogKeys(['net_margin', 'roic', 'otra', 'revenue'])).toEqual(['roic', 'net_margin', 'revenue']);
    });

    it('sin cobertura no afirma ninguna; cobertura vacía tampoco', () => {
        expect(visibleCatalogKeys(null)).toEqual([]);
        expect(visibleCatalogKeys(undefined)).toEqual([]);
        expect(visibleCatalogKeys([])).toEqual([]);
        expect(visibleCatalogKeys([...SCREENER_CATALOG_KEYS])).toEqual([...SCREENER_CATALOG_KEYS]);
    });

    it('el enlace abre el formulario con la métrica y sin valor (no ejecuta)', () => {
        const href = screenerCatalogHref('net_debt_to_ebitda');
        expect(href).toBe('/screener?tab=filtros&left=net_debt_to_ebitda&operator=%3E%3D');
        expect(href).not.toContain('right=');
    });

    it('el texto no habla de «más usadas» y los dos idiomas tienen las claves', () => {
        expect(Object.keys(en.screens.catalog).sort()).toEqual(Object.keys(es.screens.catalog).sort());
        expect(es.screens.catalog.subtitle).toContain('No es un ranking de uso');
        expect(en.screens.catalog.subtitle).toContain('Not a usage ranking');
        expect(es.screens.catalog.title).not.toMatch(/más usad/i);
        expect(es.screens.saveThisFilter).toBe('Guardar este filtro');
        expect(en.screens.saveThisFilter).toBe('Save this filter');
    });
});

describe('SaveFilterForm', () => {
    beforeEach(() => vi.clearAllMocks());

    const fields = (container: HTMLElement) => Object.fromEntries(
        [...container.querySelectorAll('input[type=hidden]')].map((i) => [(i as HTMLInputElement).name, (i as HTMLInputElement).value]));

    it('envía un criterio con el nombre y la dirección de ranking', () => {
        const { container, getByRole } = render(<LocaleProvider locale="es"><SaveFilterForm label="Guardar este filtro" successMessage="ok" values={{ name: 'ROIC ≥ 15 %', left: 'roic', operator: '>=', right: '0.15', rankingFormula: 'roic', rankingDirection: 'asc' }} /></LocaleProvider>);
        fireEvent.click(getByRole('button', { name: 'Guardar este filtro' }));
        // CBR-05 (#9573): el criterio lleva su universo (hidden input all/watchlist).
        expect(fields(container)).toEqual({ name: 'ROIC ≥ 15 %', left: 'roic', operator: '>=', right: '0.15', ranking_formula: 'roic', ranking_direction: 'asc', universe: 'all' });
        expect(getByRole('button', { name: 'Guardar filtro' })).toBeTruthy();
    });

    it('sin ranking: fórmula vacía y dirección desc; dirección desconocida cae a desc', () => {
        const a = render(<LocaleProvider locale="es"><SaveFilterForm label="g" successMessage="ok" values={{ name: 'n', left: 'roic', operator: '>', right: '1' }} /></LocaleProvider>);
        fireEvent.click(a.getByRole('button', { name: 'g' }));
        expect(fields(a.container)).toMatchObject({ ranking_formula: '', ranking_direction: 'desc' });
        const b = render(<LocaleProvider locale="es"><SaveFilterForm label="g" successMessage="ok" values={{ name: 'n', left: 'roic', operator: '>', right: '1', rankingFormula: null, rankingDirection: 'raro' }} /></LocaleProvider>);
        fireEvent.click(b.getByRole('button', { name: 'g' }));
        expect(fields(b.container)).toMatchObject({ ranking_formula: '', ranking_direction: 'desc' });
    });

    it('la página lo monta solo en resultados (un criterio) y el catálogo sale de la cobertura', () => {
        const page = readFileSync('components/screeners/ScreenersWorkspace.tsx', 'utf8');
        expect(page).toContain('result.criteria.length === 1');
        expect(page.match(/<SaveFilterForm/g)).toHaveLength(1);
        expect(page).toContain('visibleCatalogKeys(metricCoverage)');
    });

    it('el clic no guarda en silencio: abre la confirmación con la pregunta por los avisos (desmarcada) y la ayuda', () => {
        render(<LocaleProvider locale="es"><SaveFilterForm label="Guardar este filtro" successMessage="ok" values={{ name: 'ROIC ≥ 15 %', left: 'roic', operator: '>=', right: '0.15' }} /></LocaleProvider>);
        fireEvent.click(screen.getByRole('button', { name: 'Guardar este filtro' }));
        expect(screen.getByText('Se guardará el filtro «ROIC ≥ 15 %».')).toBeTruthy();
        expect(screen.getByText(/se agrupan las coincidencias por screener y día/)).toHaveTextContent(/canales externos que tengas activos/);
        const checkbox = screen.getByLabelText('Avisar de nuevas coincidencias') as HTMLInputElement;
        expect(checkbox.checked).toBe(false);
        expect(createSavedScreenResult).not.toHaveBeenCalled();
    });

    it.each([
        ['es', 'Guardar este filtro', 'Avisar de nuevas coincidencias', 'Cancelar', 'Guardar filtro', 'Filtro guardado. Avisos: desactivados — actívalos en «Editar o eliminar».', 'Filtro guardado. Avisos de nuevas coincidencias activados.'],
        ['en', 'Save this filter', 'Alert me to new matches', 'Cancel', 'Save filter', 'Filter saved. Alerts: off — turn them on under “Edit or delete”.', 'Filter saved. Alerts for new matches are on.'],
    ] as const)('marca explícita y confirmación ligadas al FormData (%s)', async (locale, open, optIn, cancel, submit, off, on) => {
        const values = { name: 'ROIC', left: 'roic', operator: '>=', right: '0.15', rankingFormula: 'roe', rankingDirection: 'asc' };
        const renderForm = () => render(<LocaleProvider locale={locale}><SaveFilterForm label={open} successMessage="fallback" values={values} /></LocaleProvider>);
        const click = (name: string) => fireEvent.click(screen.getByRole('button', { name }));
        const checkbox = () => screen.getByRole('checkbox', { name: optIn });
        const first = renderForm();
        click(open);
        expect(checkbox()).not.toBeChecked();
        fireEvent.click(checkbox());
        expect(checkbox()).toBeChecked();
        click(cancel);
        expect(screen.queryByRole('checkbox', { name: optIn })).not.toBeInTheDocument();
        click(open);
        expect(checkbox()).not.toBeChecked();
        expect(createSavedScreenResult).not.toHaveBeenCalled();
        click(submit);
        expect(await screen.findByText(off)).toHaveAttribute('role', 'status');
        expect(toastMock.success).toHaveBeenLastCalledWith(off);
        first.unmount();

        renderForm();
        click(open);
        fireEvent.click(checkbox());
        click(submit);
        expect(await screen.findByText(on)).toHaveAttribute('role', 'status');
        expect(toastMock.success.mock.calls).toEqual([[off], [on]]);
        const defaultPayload = { name: 'ROIC', left: 'roic', operator: '>=', right: '0.15', ranking_formula: 'roe', ranking_direction: 'asc', universe: 'all' };
        expect(vi.mocked(createSavedScreenResult).mock.calls.map(([payload]) => Object.fromEntries(payload))).toEqual([
            defaultPayload,
            { ...defaultPayload, alerts_enabled: 'on' },
        ]);
    });
});
