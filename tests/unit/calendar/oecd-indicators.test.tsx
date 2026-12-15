import { render, screen } from '@testing-library/react';
import { openInfoTips } from './info-tips';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ usePathname: () => '/macro-calendar' }));

import { OecdSection } from '@/components/calendar/OecdIndicators';
import type { OecdIndicator, OecdIndicatorsResult } from '@/lib/actions/macro-calendar.actions';

// Cita exigida por los términos de la OCDE (backend, oecd_macro_service.cita).
const CITA = 'OECD (2026), Monthly unemployment rates (OECD.SDD.TPS, DSD_LFS@DF_IALFS_UNE_M), https://sdmx.oecd.org/public/rest/v1/data/OECD.SDD.TPS,DSD_LFS@DF_IALFS_UNE_M (consultado el 2026-12-08).';
const base = {
    fuente: 'OCDE (SDMX)',
    fuente_url: 'https://data-explorer.oecd.org/',
    territorio: 'España',
    actualizado: '2026-10',
    unidad: '% de la población activa',
    aviso: null,
};
const paro = (id: string, over: Partial<OecdIndicator> = {}): OecdIndicator => ({
    ...base, id, nombre: 'x', valor: 10.3, periodo: '2026-10', periodo_texto: 'x', estado: 'ok', ...over,
});
const data = (...indicators: OecdIndicator[]): OecdIndicatorsResult => ({ status: 'ok', atribucion: CITA, indicators });
const view = (d: OecdIndicatorsResult | null) =>
    render(<OecdSection data={d}
        formatValue={(v) => v.toLocaleString('es-ES', { minimumFractionDigits: 1, maximumFractionDigits: 2 })} />);

describe('OecdSection', () => {
    it('país, cifra con decimales publicados, mes y unidad', () => {
        const { container } = view(data(paro('oecd_paro_esp'), paro('oecd_paro_mex', { territorio: 'México', valor: 2.894772 })));
        expect(screen.getByText('Tasa de paro (desestacionalizada) · España')).toBeInTheDocument();
        expect(screen.getByText('10,3 %')).toBeInTheDocument();
        // Precisión legible: 2,894772 se pinta 2,89, no con 6 decimales.
        expect(screen.getByText('2,89 %')).toBeInTheDocument();
        expect(container.textContent).toContain('Dato de 2026-10');
        expect(container.textContent).toContain('% de la población activa');
    });
    it('muestra la cita exigida por la OCDE y la fuente', () => {
        view(data(paro('oecd_paro_esp')));
        expect(screen.getByText(CITA)).toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'Fuente: OCDE (SDMX)' })).toHaveAttribute('href', base.fuente_url);
    });
    it('sin ninguna serie con valor declara el vacío en el cuerpo, sin cifra inventada', () => {
        const { container } = view(data(
            paro('oecd_paro_esp', { valor: null, periodo: null, estado: 'sin_datos', aviso: 'x' }),
            // Payload incoherente (cifra con estado sin_datos): el estado manda.
            paro('oecd_ipc_esp', { valor: 9, estado: 'sin_datos', aviso: 'x' }),
        ));
        expect(container).not.toBeEmptyDOMElement();
        expect(screen.getByText(/La OCDE no publica este dato/)).toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'Reintentar' })).toHaveAttribute('href', '/macro-calendar');
    });
    it('paro e IPC del mismo país no comparten etiqueta ni unidad', () => {
        // Regresión auditoría 2026-12-15: el IPC salía como «tasa de paro».
        const { container } = view(data(
            paro('oecd_paro_esp'),
            paro('oecd_ipc_esp', { valor: 2.924468, unidad: '% interanual' }),
        ));
        expect(screen.getByText('Tasa de paro (desestacionalizada) · España')).toBeInTheDocument();
        expect(screen.getByText('Inflación IPC (interanual) · España')).toBeInTheDocument();
        expect(screen.getByText('10,3 %')).toBeInTheDocument();
        expect(screen.getByText('2,92 %')).toBeInTheDocument();
        expect(container.textContent).toContain('% interanual');
    });
    it('desfasado: muestra la cifra con aviso ámbar', () => {
        view(data(paro('oecd_paro_esp', { estado: 'desfasado', periodo: '2026-05', aviso: 'x' })));
        openInfoTips();
        expect(screen.getByText('10,3 %')).toBeInTheDocument();
        expect(screen.getByRole('status').textContent).toContain('desfasado');
    });
    it('backend caído (data null): vacío declarado con reintento, sin romper la página', () => {
        const { container } = view(null);
        expect(container).not.toBeEmptyDOMElement();
        expect(screen.getByText(/Sin datos de la OCDE/)).toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'Reintentar' })).toHaveAttribute('href', '/macro-calendar');
    });

    it('series duplicadas bajo la misma etiqueta: una sola fila, la más reciente', () => {
        view(data(
            paro('oecd_paro_esp', { valor: 10.3, periodo: '2026-09' }),
            paro('oecd_paro_esp', { valor: 10.1, periodo: '2026-10' }),
        ));
        expect(screen.getAllByText('Tasa de paro (desestacionalizada) · España')).toHaveLength(1);
        expect(screen.getByText('10,1 %')).toBeInTheDocument();
        expect(screen.queryByText('10,3 %')).toBeNull();
    });
});
