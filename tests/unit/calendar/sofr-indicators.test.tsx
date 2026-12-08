import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ usePathname: () => '/macro-calendar' }));

import { SofrSection } from '@/components/calendar/SofrIndicators';
import type { SofrIndicator, SofrIndicatorsResult } from '@/lib/actions/macro-calendar.actions';
import { t } from '@/lib/i18n/t';

const ATRIBUCION = '© 2026 Federal Reserve Bank of New York. Content from the New York Fed subject to the Terms of Use at newyorkfed.org.';
const base = {
    fuente: 'Federal Reserve Bank of New York' as const,
    fuente_url: 'https://www.newyorkfed.org/markets/reference-rates/sofr/',
    territorio: 'Estados Unidos',
    actualizado: '2026-12-07',
    unidad: '% anual',
    aviso: null,
};
const sofr = (over: Partial<SofrIndicator> = {}): SofrIndicator => ({
    ...base, id: 'sofr', nombre: 'x', valor: 3.91, periodo: '2026-12-04', periodo_texto: 'x', estado: 'ok', actualizado: '2026-12-04', ...over,
});
const media30 = (over: Partial<SofrIndicator> = {}): SofrIndicator => ({
    ...base, id: 'sofr_media_30', nombre: 'x', valor: 3.93468, periodo: '2026-12-07', periodo_texto: 'x', estado: 'ok', ...over,
});
const data = (...indicators: SofrIndicator[]): SofrIndicatorsResult => ({ status: 'ok', atribucion: ATRIBUCION, indicators });
const view = (d: SofrIndicatorsResult | null) =>
    render(<SofrSection data={d}
        formatValue={(v) => v.toLocaleString('es-ES', { minimumFractionDigits: 5, maximumFractionDigits: 5 })}
        formatDate={(iso) => `FECHA ${iso}`} />);

describe('SofrSection', () => {
    it('tipos sin redondear, fecha, fuente y atribución verbatim del NY Fed', () => {
        const { container } = view(data(sofr(), media30()));
        expect(screen.getByText('3,91000 %')).toBeInTheDocument();
        expect(screen.getByText('3,93468 %')).toBeInTheDocument();
        expect(container.textContent).toContain('SOFR, media a 30 días');
        expect(container.textContent).toContain('Dato del 2026-12-07');
        const links = screen.getAllByRole('link', { name: 'Fuente: Federal Reserve Bank of New York (SOFR)' });
        expect(links).toHaveLength(2);
        expect(links[0]).toHaveAttribute('href', base.fuente_url);
    });
    it('muestra verbatim la atribución exigida por los términos del NY Fed', () => {
        view(data(sofr()));
        expect(screen.getByText(ATRIBUCION)).toBeInTheDocument();
    });
    it('sin valor: avisa y no inventa cifra', () => {
        view(data(media30({ valor: null, estado: 'sin_datos', aviso: 'x' })));
        expect(screen.queryByText('3,93468 %')).toBeNull();
        expect(screen.getByText(t('calendar.macro.sofrNoValue'))).toBeInTheDocument();
    });
    it('no_disponible: aviso sin cifra', () => {
        view(data(sofr({ valor: null, periodo: null, estado: 'no_disponible', aviso: 'x' })));
        expect(screen.getByText(t('calendar.macro.sofrUnavailable'))).toBeInTheDocument();
    });
    it('desfasado: muestra la cifra con aviso ámbar', () => {
        view(data(sofr({ estado: 'desfasado', aviso: 'x' })));
        expect(screen.getByText('3,91000 %')).toBeInTheDocument();
        expect(screen.getByRole('status').textContent).toContain('desfasado');
    });
    it('backend caído (data null): bloque en no_disponible sin romper la página', () => {
        view(null);
        expect(screen.getByText(t('calendar.macro.sofrUnavailable'))).toBeInTheDocument();
    });
});
