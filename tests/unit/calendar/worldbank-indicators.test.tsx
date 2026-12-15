import { render, screen } from '@testing-library/react';
import { openInfoTips } from './info-tips';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ usePathname: () => '/macro-calendar' }));

import { groupOf, WorldBankSection } from '@/components/calendar/WorldBankIndicators';
import type { WorldBankIndicator, WorldBankIndicatorsResult } from '@/lib/actions/macro-calendar.actions';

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
        expect(groupOf('wb_crecimiento_esp')).toBe('wb_crecimiento');
        expect(groupOf('wb_poblacion_mex')).toBe('wb_poblacion');
        // Serie nueva del backend sin grupo: nunca se disfraza de PIB.
        expect(groupOf('wb_deuda_esp')).toBeNull();
    });
});

describe('WorldBankSection', () => {
    it('agrupa por indicador con pais, cifra, año y unidad', () => {
        const { container } = view(data(wb('wb_pib_esp'), wb('wb_pib_usa', { territorio: 'Estados Unidos' })));
        expect(screen.getByText('PIB (US$ corrientes) · España')).toBeInTheDocument();
        expect(screen.getByText('PIB (US$ corrientes) · Estados Unidos')).toBeInTheDocument();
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
    it('sin ninguna serie con valor declara el vacío en el cuerpo, sin cifra inventada', () => {
        const { container } = view(data(
            wb('wb_precios_usa', { valor: null, periodo: null, estado: 'sin_datos', aviso: 'x' }),
            wb('wb_pib_esp', { valor: null, periodo: null, estado: 'no_disponible', aviso: 'x' }),
            // Payload incoherente (cifra con estado sin_datos): el estado manda.
            wb('wb_comercio_esp', { valor: 9, estado: 'sin_datos', aviso: 'x' }),
        ));
        expect(container).not.toBeEmptyDOMElement();
        expect(screen.getByText(/Sin datos del Banco Mundial/)).toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'Reintentar' })).toHaveAttribute('href', '/macro-calendar');
    });
    it('crecimiento y PIB del mismo país no comparten etiqueta ni unidad', () => {
        // Regresión auditoría 2026-12-15: wb_crecimiento caía en el grupo
        // wb_pib y el 2,82 % salía como «PIB · España» en USD.
        const { container } = view(data(
            wb('wb_pib_esp', { valor: 1906453309985.88 }),
            wb('wb_crecimiento_esp', { valor: 2.82 }),
        ));
        expect(screen.getByText('PIB (US$ corrientes) · España')).toBeInTheDocument();
        expect(screen.getByText('Crecimiento del PIB · España')).toBeInTheDocument();
        expect(screen.getByText('wb_crecimiento:2.82')).toBeInTheDocument();
        expect(container.textContent).toContain('% anual');
    });
    it('serie sin grupo se etiqueta con nombre y unidad del backend', () => {
        view(data(wb('wb_deuda_esp', { nombre: 'Deuda pública · España', unidad: '% del PIB', valor: 101.8 })));
        expect(screen.getByText('Deuda pública · España')).toBeInTheDocument();
        expect(screen.getByText('null:101.8')).toBeInTheDocument();
    });
    it('desfasado: muestra la cifra con aviso ámbar', () => {
        view(data(wb('wb_pib_esp', { estado: 'desfasado', periodo: '2023', aviso: 'x' })));
        openInfoTips();
        expect(screen.getByText('wb_pib:1')).toBeInTheDocument();
        expect(screen.getByRole('status').textContent).toContain('desfasado');
    });
    it('backend caído (data null): vacío declarado con reintento, sin romper la página', () => {
        const { container } = view(null);
        expect(container).not.toBeEmptyDOMElement();
        expect(screen.getByText(/Sin datos del Banco Mundial/)).toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'Reintentar' })).toHaveAttribute('href', '/macro-calendar');
    });

    it('series duplicadas bajo la misma etiqueta: una sola fila, la más reciente', () => {
        view(data(
            wb('wb_pib_esp', { valor: 1, periodo: '2024' }),
            wb('wb_pib_esp', { valor: 2, periodo: '2025' }),
        ));
        expect(screen.getAllByText('PIB (US$ corrientes) · España')).toHaveLength(1);
        expect(screen.getByText('wb_pib:2')).toBeInTheDocument();
        expect(screen.queryByText('wb_pib:1')).toBeNull();
    });
});
