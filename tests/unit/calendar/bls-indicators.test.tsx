import { render, screen } from '@testing-library/react';
import { openInfoTips } from './info-tips';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ usePathname: () => '/macro-calendar' }));

import { BlsSection } from '@/components/calendar/BlsIndicators';
import type { BlsIndicator, BlsIndicatorsResult } from '@/lib/actions/macro-calendar.actions';
import { t } from '@/lib/i18n/t';

// Fecha de consulta y descargo exigidos por los terminos del BLS (backend, bls_macro_service.atribucion).
const ATRIBUCION = 'Fuente: U.S. Bureau of Labor Statistics (BLS), API pública, datos consultados el 8 de diciembre de 2026. BLS.gov no puede garantizar los datos ni los análisis derivados de ellos una vez recuperados de BLS.gov.';
const bls = (id: string, over: Partial<BlsIndicator> = {}): BlsIndicator => ({
    id, nombre: 'Tasa de paro, EE. UU.', unidad: '% de la población activa',
    fuente: 'U.S. Bureau of Labor Statistics (BLS)', fuente_url: 'https://data.bls.gov/timeseries/LNS14000000',
    territorio: 'Estados Unidos', actualizado: '2026-11', valor: 4, periodo: '2026-11', periodo_texto: 'noviembre de 2026',
    estado: 'ok', aviso: null, ...over,
});
const data = (...indicators: BlsIndicator[]): BlsIndicatorsResult => ({ status: 'ok', atribucion: ATRIBUCION, indicators });
const view = (d: BlsIndicatorsResult | null) => render(<BlsSection data={d} formatValue={(id, v) => `${id}:${v}`} />);

describe('BlsSection', () => {
    it('cifra con nombre, unidad y mes de la fuente', () => {
        const { container } = view(data(bls('bls_paro')));
        expect(screen.getByText('bls_paro:4')).toBeInTheDocument();
        expect(container.textContent).toContain('Tasa de paro, EE. UU.');
        expect(container.textContent).toContain('% de la población activa');
        expect(container.textContent).toContain('Dato de noviembre de 2026');
    });
    it('atribucion con fecha de consulta y descargo, y enlace a la fuente', () => {
        view(data(bls('bls_paro')));
        expect(screen.getByText(ATRIBUCION)).toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'Fuente: U.S. Bureau of Labor Statistics (BLS)' })).toHaveAttribute('href', 'https://data.bls.gov/timeseries/LNS14000000');
    });
    it('dato preliminar o desfasado: la cifra sale con el aviso del backend', () => {
        view(data(bls('bls_empleo', { valor: 159209, aviso: 'Dato preliminar según el BLS.' })));
        openInfoTips();
        expect(screen.getByText('bls_empleo:159209')).toBeInTheDocument();
        expect(screen.getByRole('status')).toHaveTextContent('Dato preliminar según el BLS.');
    });
    it('sin_datos y no_disponible: ninguna cifra y su aviso propio', () => {
        view(data(bls('bls_paro', { estado: 'sin_datos', valor: null, periodo: null }), bls('bls_cpi', { estado: 'no_disponible', valor: null, periodo: null })));
        openInfoTips();
        expect(screen.queryByText(/^bls_/)).toBeNull();
        expect(screen.getAllByText(t('calendar.macro.blsNoValue')).length).toBeGreaterThan(0);
        expect(screen.getAllByText(t('calendar.macro.blsUnavailable')).length).toBeGreaterThan(0);
    });
    it('payload incoherente (cifra con estado sin_datos): nunca se pinta la cifra', () => {
        view(data(bls('bls_paro', { estado: 'sin_datos', valor: 9 })));
        expect(screen.queryByText('bls_paro:9')).toBeNull();
    });
    it('estado ok pero sin valor: ni cifra ni mes suelto', () => {
        const { container } = view(data(bls('bls_paro', { valor: null })));
        expect(container.textContent).not.toContain('Dato de');
    });
    it('data null o lista vacia: aviso sin cifras', () => {
        view(null);
        expect(screen.getByRole('status')).toHaveTextContent(t('calendar.macro.blsUnavailable'));
    });
    it('lista vacia con datos: aviso y sin atribucion suelta', () => {
        view({ status: 'unavailable', atribucion: ATRIBUCION, indicators: [] });
        expect(screen.getByRole('status')).toHaveTextContent(t('calendar.macro.blsUnavailable'));
        expect(screen.queryByText(ATRIBUCION)).toBeNull();
    });
});
