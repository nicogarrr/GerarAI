import { render, screen } from '@testing-library/react';
import { openInfoTips } from './info-tips';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ usePathname: () => '/macro-calendar' }));

import { groupOf, WorldBankSection } from '@/components/calendar/WorldBankIndicators';
import type { WorldBankIndicator, WorldBankIndicatorsResult } from '@/lib/actions/macro-calendar.actions';
import { t } from '@/lib/i18n/t';

// Atribucion exigida por CC BY 4.0 (backend, worldbank_macro_service.ATRIBUCION).
const ATRIBUCION = 'Fuente: Banco Mundial, World Development Indicators (data.worldbank.org), licencia CC BY 4.0 (creativecommons.org/licenses/by/4.0/). Datos redondeados para su visualización.';
const base = {
    fuente: 'Banco Mundial (World Development Indicators)',
    fuente_url: 'https://data.worldbank.org/indicator/NY.GDP.MKTP.CD',
    territorio: 'España',
    actualizado: '2025',
    aviso: null,
};
const wb = (id: string, over: Partial<WorldBankIndicator> = {}): WorldBankIndicator => ({
    ...base, id, nombre: 'x', unidad: 'x', valor: 1, periodo: '2025', periodo_texto: 'x', estado: 'ok', ...over,
});
const data = (...indicators: WorldBankIndicator[]): WorldBankIndicatorsResult => ({ status: 'ok', atribucion: ATRIBUCION, indicators });
const view = (d: WorldBankIndicatorsResult | null) =>
    render(<WorldBankSection data={d}
        formatValue={(group, v) => `${group}:${v}`} />);

describe('groupOf', () => {
    it('agrupa por prefijo de indicador', () => {
        expect(groupOf('wb_pib_esp')).toBe('wb_pib');
        expect(groupOf('wb_poblacion_mex')).toBe('wb_poblacion');
    });
});

describe('WorldBankSection', () => {
    it('agrupa por indicador con pais, cifra, año y unidad', () => {
        const { container } = view(data(wb('wb_pib_esp'), wb('wb_pib_usa', { territorio: 'Estados Unidos' })));
        expect(screen.getByText('España')).toBeInTheDocument();
        expect(screen.getByText('Estados Unidos')).toBeInTheDocument();
        expect(screen.getAllByText('wb_pib:1')).toHaveLength(2);
        expect(container.textContent).toContain('PIB (US$ corrientes)');
        expect(container.textContent).toContain('Dato de 2025');
        expect(container.textContent).toContain('USD corrientes');
    });
    it('muestra la atribución CC BY 4.0 y la fuente', () => {
        view(data(wb('wb_pib_esp')));
        expect(screen.getByText(ATRIBUCION)).toBeInTheDocument();
        const link = screen.getByRole('link', { name: 'Fuente: Banco Mundial (WDI)' });
        expect(link).toHaveAttribute('href', base.fuente_url);
    });
    it('sin valor: avisa y no inventa cifra', () => {
        view(data(wb('wb_precios_usa', { valor: null, periodo: null, estado: 'sin_datos', aviso: 'x' })));
        expect(screen.queryByText('wb_precios:1')).toBeNull();
        expect(screen.getByText(t('calendar.macro.wbNoValue'))).toBeInTheDocument();
    });
    it('no_disponible: aviso sin cifra', () => {
        view(data(wb('wb_pib_esp', { valor: null, periodo: null, estado: 'no_disponible', aviso: 'x' })));
        expect(screen.getByText(t('calendar.macro.wbUnavailable'))).toBeInTheDocument();
    });
    it('payload incoherente (cifra con estado sin_datos): nunca se muestra la cifra', () => {
        // Defensivo: si el backend mandara valor con un estado sin dato, el
        // estado manda y la cifra no se pinta.
        view(data(wb('wb_pib_esp', { valor: 9, estado: 'sin_datos', aviso: 'x' })));
        expect(screen.queryByText('wb_pib:9')).toBeNull();
        expect(screen.getByText(t('calendar.macro.wbNoValue'))).toBeInTheDocument();
    });
    it('desfasado: muestra la cifra con aviso ámbar', () => {
        view(data(wb('wb_pib_esp', { estado: 'desfasado', periodo: '2023', aviso: 'x' })));
        openInfoTips();
        expect(screen.getByText('wb_pib:1')).toBeInTheDocument();
        expect(screen.getByRole('status').textContent).toContain('desfasado');
    });
    it('backend caído (data null): bloque en no_disponible sin romper la página', () => {
        view(null);
        expect(screen.getByText(t('calendar.macro.wbUnavailable'))).toBeInTheDocument();
    });
});
