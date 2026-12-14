import { render, screen } from '@testing-library/react';
import { openInfoTips } from './info-tips';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ usePathname: () => '/macro-calendar' }));

import { TreasurySection } from '@/components/calendar/TreasuryIndicators';
import type { TreasuryIndicator, TreasuryIndicatorsResult } from '@/lib/actions/macro-calendar.actions';
import { t } from '@/lib/i18n/t';

const base = {
    fuente: 'US Department of the Treasury' as const,
    fuente_url: 'https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_yield_curve',
    territorio: 'Estados Unidos',
    actualizado: '2026-12-07',
    unidad: '% anual (tipo nominal)',
    aviso: null,
};
const t10 = (over: Partial<TreasuryIndicator> = {}): TreasuryIndicator => ({
    ...base, id: 'treasury_10y', nombre: 'x', valor: 5.01, periodo: '2026-12-07', periodo_texto: 'x', estado: 'ok', ...over,
});
const t2 = (over: Partial<TreasuryIndicator> = {}): TreasuryIndicator => ({
    ...base, id: 'treasury_2y', nombre: 'x', valor: 4.79, periodo: '2026-12-07', periodo_texto: 'x', estado: 'ok', ...over,
});
const data = (...indicators: TreasuryIndicator[]): TreasuryIndicatorsResult => ({ status: 'ok', indicators });
const view = (d: TreasuryIndicatorsResult | null) =>
    render(<TreasurySection data={d}
        formatValue={(v) => v.toLocaleString('es-ES', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
        formatDate={(iso) => `FECHA ${iso}`} />);

describe('TreasurySection', () => {
    it('tipos con unidad, fecha y fuente visibles en español, sin redondear', () => {
        const { container } = view(data(t10(), t2()));
        expect(screen.getByText('5,01 %')).toBeInTheDocument();
        expect(screen.getByText('4,79 %')).toBeInTheDocument();
        expect(container.textContent).toContain('Bono del Tesoro de EE. UU. a 10 años');
        expect(container.textContent).toContain('% anual (tipo nominal)');
        expect(container.textContent).toContain('Dato del 2026-12-07');
        expect(container.textContent).toContain('Curva del FECHA 2026-12-07');
        const links = screen.getAllByRole('link', { name: 'Fuente: US Department of the Treasury (curva diaria)' });
        expect(links).toHaveLength(2);
        expect(links[0]).toHaveAttribute('href', base.fuente_url);
    });
    it('sin valor: avisa y no inventa cifra', () => {
        view(data(t10({ valor: null, estado: 'sin_datos', aviso: 'x' })));
        expect(screen.queryByText('5,01 %')).toBeNull();
        expect(screen.getByText(t('calendar.macro.treasuryNoValue'))).toBeInTheDocument();
    });
    it('no_disponible: aviso sin cifra', () => {
        view(data(t10({ valor: null, periodo: null, estado: 'no_disponible', aviso: 'x' })));
        expect(screen.getByText(t('calendar.macro.treasuryUnavailable'))).toBeInTheDocument();
    });
    it('desfasado: muestra la cifra con aviso ámbar', () => {
        view(data(t10({ estado: 'desfasado', aviso: 'x' })));
        openInfoTips();
        expect(screen.getByText('5,01 %')).toBeInTheDocument();
        expect(screen.getByRole('status').textContent).toContain('desfasado');
    });
    it('backend caído (data null): bloque en no_disponible sin romper la página', () => {
        view(null);
        expect(screen.getByText(t('calendar.macro.treasuryUnavailable'))).toBeInTheDocument();
    });
});
