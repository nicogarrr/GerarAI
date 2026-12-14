import { render, screen } from '@testing-library/react';
import { openInfoTips } from './info-tips';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ usePathname: () => '/macro-calendar' }));

import { EurostatSection, eurostatPeriodLabel } from '@/components/calendar/EurostatIndicators';
import type { EurostatIndicator, EurostatIndicatorsResult } from '@/lib/actions/macro-calendar.actions';
import { t } from '@/lib/i18n/t';

const base = {
    fuente: 'Eurostat' as const,
    fuente_url: 'https://ec.europa.eu/eurostat/databrowser/view/une_rt_m/default/table',
    dataset: 'une_rt_m',
    geo: 'EA21',
    territorio: 'Área euro – 21 países (desde 2026)',
    actualizado: '2026-12-02',
    aviso: null,
};
const paro = (over: Partial<EurostatIndicator> = {}): EurostatIndicator => ({
    ...base, id: 'paro_area_euro', nombre: 'x', unidad: 'x', valor: 6.6, periodo: '2026-10', periodo_texto: 'octubre de 2026', estado: 'ok', ...over,
});
const pib = (over: Partial<EurostatIndicator> = {}): EurostatIndicator => ({
    ...base, id: 'pib_area_euro', nombre: 'x', unidad: 'x', valor: 0.4, periodo: '2026-Q3', periodo_texto: 'x', estado: 'ok', ...over,
});
const paroEs = (over: Partial<EurostatIndicator> = {}): EurostatIndicator => ({
    ...base, id: 'paro_espana', geo: 'ES', territorio: 'España', nombre: 'x', unidad: 'x', valor: 10.5, periodo: '2026-10', periodo_texto: 'octubre de 2026', estado: 'ok', ...over,
});
const data = (...indicators: EurostatIndicator[]): EurostatIndicatorsResult => ({ status: 'ok', indicators });
const view = (d: EurostatIndicatorsResult | null) =>
    render(<EurostatSection data={d} formatValue={(v) => v.toFixed(1).replace('.', ',')} formatDate={(iso) => `FECHA ${iso}`} />);

describe('EurostatSection', () => {
    it('cifra con fuente, periodo y fecha de actualizacion visibles en español', () => {
        const { container } = view(data(paro(), pib()));
        expect(screen.getByText('6,6 %')).toBeInTheDocument();
        expect(screen.getByText('0,4 %')).toBeInTheDocument();
        expect(container.textContent).toContain('Dato de octubre de 2026');
        expect(container.textContent).toContain('Dato de 3.º trimestre de 2026');
        expect(container.textContent).toContain('Actualizado por Eurostat el FECHA 2026-12-02');
        const links = screen.getAllByRole('link', { name: 'Fuente: Eurostat' });
        expect(links).toHaveLength(2);
        expect(links[0]).toHaveAttribute('href', base.fuente_url);
        expect(screen.queryByRole('status')).toBeNull();
    });
    it('comparativa España: la fila española se nombra como España, no como área euro', () => {
        const { container } = view(data(paro(), paroEs()));
        expect(container.textContent).toContain('Tasa de paro, área euro');
        expect(container.textContent).toContain('Tasa de paro, España');
        expect(screen.getByText('10,5 %')).toBeInTheDocument();
    });
    it('desfasado: la cifra sale con su periodo y un aviso, no escondida', () => {
        view(data(paro({ estado: 'desfasado', periodo: '2026-03' })));
        openInfoTips();
        expect(screen.getByText('6,6 %')).toBeInTheDocument();
        expect(screen.getByRole('status').textContent).toMatch(/^Dato desfasado: .+\.$/);
    });
    it('sin_datos: ninguna cifra, aviso', () => {
        view(data(paro({ estado: 'sin_datos', valor: null, periodo: null })));
        expect(screen.queryByText(/%$/)).toBeNull();
        expect(screen.getByText(t('calendar.macro.eurostatNoValue'))).toBeInTheDocument();
    });
    it('no_disponible: ninguna cifra, aviso de que no responde', () => {
        view(data(pib({ estado: 'no_disponible', valor: null, periodo: null, actualizado: null })));
        expect(screen.queryByText(/%$/)).toBeNull();
        expect(screen.getByText(t('calendar.macro.eurostatUnavailable'))).toBeInTheDocument();
    });
    it('un estado sin valor nunca pinta el valor aunque el backend lo enviase', () => {
        view(data(paro({ estado: 'sin_datos', valor: 6.6, periodo: '2026-10' })));
        expect(screen.queryByText('6,6 %')).toBeNull();
    });
    it('respuesta sin indicadores: aviso, no una lista vacia muda', () => {
        view({ status: 'unavailable', indicators: [] });
        expect(screen.getByRole('status')).toHaveTextContent(t('calendar.macro.eurostatUnavailable'));
    });
    it('datos null (peticion fallida): bloque con aviso, sin cifras', () => {
        view(null);
        expect(screen.getByRole('status')).toHaveTextContent(t('calendar.macro.eurostatUnavailable'));
        expect(screen.queryByText(/%$/)).toBeNull();
    });
});

describe('eurostatPeriodLabel', () => {
    it('mensual y trimestral; formato desconocido tal cual', () => {
        expect(eurostatPeriodLabel('2026-10', t, 'es')).toBe('octubre de 2026');
        expect(eurostatPeriodLabel('2026-Q1', t, 'es')).toBe('1.º trimestre de 2026');
        expect(eurostatPeriodLabel('2026-13', t, 'es')).toBe('2026-13');
        expect(eurostatPeriodLabel('2026-W44', t, 'es')).toBe('2026-W44');
    });
});
