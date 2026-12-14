import { render, screen } from '@testing-library/react';
import { openInfoTips } from './info-tips';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ usePathname: () => '/macro-calendar' }));

import { SofrSection } from '@/components/calendar/SofrIndicators';
import type { SofrIndicator, SofrIndicatorsResult } from '@/lib/actions/macro-calendar.actions';
import { t } from '@/lib/i18n/t';

// Avisos VERBATIM de newyorkfed.org/privacy/termsofuse [leidos 2026-12-08]:
// el especifico de Reference Rates (corchetes cumplimentados, sin año) y el de DTCC.
const AVISO_NYFED = 'The SOFR data and SOFR Averages data is subject to the Terms of Use posted at newyorkfed.org. The New York Fed is not responsible for publication of the SOFR data and SOFR Averages data by GerarAI, does not sanction or endorse any particular republication, and has no liability for your use.';
const AVISO_DTCC = 'The Secured Overnight Financing Rate (SOFR) Data and Broad General Collateral Rate (BGCR) Data are calculated using data provided under a license granted to the New York Fed by DTCC Solutions LLC (“Solutions”), an affiliate of The Depository Trust & Clearing Corporation. Solutions, its affiliates, and third parties from which they obtained data have no liability for the content of this material.';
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
const data = (...indicators: SofrIndicator[]): SofrIndicatorsResult => ({ status: 'ok', atribucion: AVISO_NYFED, aviso_dtcc: AVISO_DTCC, indicators });
const view = (d: SofrIndicatorsResult | null) =>
    render(<SofrSection data={d}
        formatValue={(v) => v.toLocaleString('es-ES', { minimumFractionDigits: 5, maximumFractionDigits: 5 })}
        formatDailyValue={(v) => v.toLocaleString('es-ES', { minimumFractionDigits: 2, maximumFractionDigits: 5 })}
        formatDate={(iso) => `FECHA ${iso}`} />);

describe('SofrSection', () => {
    it('diario con 2-5 decimales y medias con los 5 que publica el NY Fed', () => {
        const { container } = view(data(sofr(), media30()));
        // 3.91 se muestra "3,91" (2 decimales publicados), no "3,91000".
        expect(screen.getByText('3,91 %')).toBeInTheDocument();
        expect(screen.queryByText('3,91000 %')).toBeNull();
        expect(screen.getByText('3,93468 %')).toBeInTheDocument();
        expect(container.textContent).toContain('SOFR, media a 30 días');
        expect(container.textContent).toContain('Dato del 2026-12-07');
        const links = screen.getAllByRole('link', { name: 'Fuente: Federal Reserve Bank of New York (SOFR)' });
        expect(links).toHaveLength(2);
        expect(links[0]).toHaveAttribute('href', base.fuente_url);
    });
    it('muestra verbatim el aviso de Reference Rates y el aviso DTCC', () => {
        view(data(sofr()));
        expect(screen.getByText(AVISO_NYFED)).toBeInTheDocument();
        expect(screen.getByText(AVISO_DTCC)).toBeInTheDocument();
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
        openInfoTips();
        expect(screen.getByText('3,91 %')).toBeInTheDocument();
        expect(screen.getByRole('status').textContent).toContain('desfasado');
    });
    it('backend caído (data null): bloque en no_disponible sin romper la página', () => {
        view(null);
        expect(screen.getByText(t('calendar.macro.sofrUnavailable'))).toBeInTheDocument();
    });
});
