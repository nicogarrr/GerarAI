import { render, screen } from '@testing-library/react';
import { openInfoTips } from './info-tips';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ usePathname: () => '/macro-calendar' }));

import { EcbSection, ecbMonthLabel } from '@/components/calendar/EcbIndicators';
import type { EcbIndicator, EcbIndicatorsResult } from '@/lib/actions/macro-calendar.actions';
import { t } from '@/lib/i18n/t';

const base = { fuente: 'BCE' as const, fuente_url: 'https://data.ecb.europa.eu/data/datasets/FM', aviso: null };
const mro = (over: Partial<EcbIndicator> = {}): EcbIndicator => ({
    ...base, id: 'tipo_bce_mro', nombre: 'x', unidad: '%', tipo: 'cambio', valor: 2.65, periodo: '2026-09-16', estado: 'ok', ...over,
});
const dfr = (over: Partial<EcbIndicator> = {}): EcbIndicator => ({
    ...base, id: 'tipo_bce_dfr', nombre: 'x', unidad: '%', tipo: 'cambio', valor: 2.4, periodo: '2026-09-16', estado: 'ok', ...over,
});
const eur = (over: Partial<EcbIndicator> = {}): EcbIndicator => ({
    ...base, id: 'euribor_3m', nombre: 'x', unidad: '%', tipo: 'mensual', valor: 2.79, periodo: '2026-11', estado: 'ok', ...over,
});
const bono = (over: Partial<EcbIndicator> = {}): EcbIndicator => ({
    ...base, id: 'bono_aaa_10a', nombre: 'x', unidad: '%', tipo: 'diaria', valor: 3.27, periodo: '2026-12-04', estado: 'ok', ...over,
});
const data = (...indicators: EcbIndicator[]): EcbIndicatorsResult => ({ status: 'ok', indicators });
const view = (d: EcbIndicatorsResult | null) =>
    render(<EcbSection data={d} formatValue={(v) => v.toFixed(2).replace('.', ',')} formatDate={(iso) => `FECHA ${iso}`} />);

describe('EcbSection', () => {
    it('cifras con fuente y su periodo propio: cambio, media mensual y dato diario', () => {
        const { container } = view(data(mro(), eur(), bono()));
        expect(screen.getByText('2,65 %')).toBeInTheDocument();
        expect(screen.getByText('2,79 %')).toBeInTheDocument();
        expect(screen.getByText('3,27 %')).toBeInTheDocument();
        expect(container.textContent).toContain('En vigor desde el FECHA 2026-09-16');
        expect(container.textContent).toContain('Media de noviembre de 2026');
        expect(container.textContent).toContain('Dato del FECHA 2026-12-04');
        expect(screen.getAllByRole('link', { name: 'Fuente: Banco Central Europeo' })).toHaveLength(3);
        expect(screen.queryByRole('status')).toBeNull();
    });
    it('la facilidad de depósito (DFR) se pinta con su nombre y fecha de vigencia', () => {
        const { container } = view(data(dfr(), mro()));
        expect(screen.getByText('Tipo de la facilidad de depósito')).toBeInTheDocument();
        expect(screen.getByText('2,40 %')).toBeInTheDocument();
        expect(container.textContent).toContain('En vigor desde el FECHA 2026-09-16');
    });
    it('la nota de los 2 decimales vive en la viñeta (i), no en la vista por defecto', () => {
        view(data(bono()));
        expect(screen.queryByText(/mostrados con hasta 2 decimales/)).toBeNull();
        openInfoTips();
        expect(screen.getByText(/mostrados con hasta 2 decimales/)).toBeInTheDocument();
    });
    it('desfasado: la cifra sale con su periodo y un aviso', () => {
        view(data(bono({ estado: 'desfasado', periodo: '2026-11-20' })));
        openInfoTips();
        expect(screen.getByText('3,27 %')).toBeInTheDocument();
        expect(screen.getByRole('status').textContent).toMatch(/^Dato desfasado: .+\.$/);
    });
    it('sin_datos y no_disponible: ninguna cifra y su aviso propio', () => {
        view(data(eur({ estado: 'sin_datos', valor: null, periodo: null }), bono({ estado: 'no_disponible', valor: null, periodo: null })));
        openInfoTips();
        expect(screen.queryByText(/%$/)).toBeNull();
        expect(screen.getAllByText(t('calendar.macro.ecbNoValue')).length).toBeGreaterThan(0);
        expect(screen.getAllByText(t('calendar.macro.ecbUnavailable')).length).toBeGreaterThan(0);
    });
    it('un estado sin valor nunca pinta el valor aunque el backend lo enviase', () => {
        view(data(bono({ estado: 'no_disponible', valor: 3.27 })));
        expect(screen.queryByText('3,27 %')).toBeNull();
    });
    it('estado ok pero sin valor: ni cifra ni periodo suelto', () => {
        const { container } = view(data(bono({ valor: null })));
        expect(container.textContent).not.toContain('Dato del');
    });
    it('datos null o lista vacia: aviso, sin cifras', () => {
        view(null);
        expect(screen.getByRole('status')).toHaveTextContent(t('calendar.macro.ecbUnavailable'));
    });
    it('lista vacia con datos: aviso, no una lista muda', () => {
        view({ status: 'unavailable', indicators: [] });
        expect(screen.getByRole('status')).toHaveTextContent(t('calendar.macro.ecbUnavailable'));
    });
});

describe('ecbMonthLabel', () => {
    it('mes valido en español; formato desconocido tal cual', () => {
        expect(ecbMonthLabel('2026-11', 'es')).toBe('noviembre de 2026');
        expect(ecbMonthLabel('2026-13', 'es')).toBe('2026-13');
    });
});
