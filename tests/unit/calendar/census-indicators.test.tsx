import { render, screen } from '@testing-library/react';
import { openInfoTips } from './info-tips';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ usePathname: () => '/macro-calendar' }));

import { CensusSection } from '@/components/calendar/CensusIndicators';
import type { CensusIndicator, CensusIndicatorsResult } from '@/lib/actions/macro-calendar.actions';
import { t } from '@/lib/i18n/t';
import { createTranslator } from '@/lib/i18n/translate';

const DISCLAIMER = 'This product uses the Census Bureau Data API but is not endorsed or certified by the Census Bureau.';
const base = {
    fuente: 'US Census Bureau' as const,
    fuente_url: 'https://data.census.gov/',
    territorio: 'Estados Unidos',
    actualizado: '2026-03-19',
    unidad: 'x',
    aviso: null,
};
const poblacion = (over: Partial<CensusIndicator> = {}): CensusIndicator => ({
    ...base, id: 'poblacion_usa', nombre: 'x', valor: 341784859, periodo: '2025', periodo_texto: 'x', estado: 'ok', ...over,
});
const ingreso = (over: Partial<CensusIndicator> = {}): CensusIndicator => ({
    ...base, id: 'ingreso_mediano_hogar_usa', nombre: 'x', valor: 84780, periodo: '2025', periodo_texto: 'x', estado: 'ok', ...over,
});
const data = (...indicators: CensusIndicator[]): CensusIndicatorsResult => ({ status: 'ok', disclaimer: DISCLAIMER, indicators });
const view = (d: CensusIndicatorsResult | null, locale: 'es' | 'en' = 'es') =>
    render(<CensusSection data={d} ti={createTranslator(locale)}
        formatNumber={(v) => v.toLocaleString('es-ES')}
        formatMoneyUsd={(v) => `${v.toLocaleString('es-ES')} US$`}
        formatDate={(iso) => `FECHA ${iso}`} />);

describe('CensusSection', () => {
    it.each([
        ['es', 'GerarAI aún no ha configurado la conexión con esta fuente. No se muestra ninguna cifra.'],
        ['en', 'GerarAI has not set up the connection to this source yet. No figure is shown.'],
    ] as const)('avisa del motivo tipado sin renderizar el aviso del servidor (%s)', (locale, expected) => {
        const missing = poblacion({ estado: 'no_disponible', valor: null, periodo: null, aviso: 'RAW_INTERNAL_DETAIL' });
        const { container } = view({ ...data(missing), status: 'unavailable', reason_code: 'source_not_configured' }, locale);
        expect(screen.getByRole('status')).toHaveTextContent(expected);
        expect(screen.queryByRole('list')).toBeNull();
        expect(container).not.toHaveTextContent('RAW_INTERNAL_DETAIL');
    });

    it('un código desconocido no inventa la causa ni muestra el aviso del servidor', () => {
        const missing = poblacion({ estado: 'no_disponible', valor: null, periodo: null, aviso: 'RAW_INTERNAL_DETAIL' });
        const { container } = view({ ...data(missing), status: 'unavailable', reason_code: 'unexpected' });
        expect(screen.getByRole('status')).toHaveTextContent(t('calendar.macro.censusUnavailable'));
        expect(container).not.toHaveTextContent('RAW_INTERNAL_DETAIL');
    });

    it('cifras con unidad, año, fuente y fecha del dataset visibles en español', () => {
        const { container } = view(data(poblacion(), ingreso()));
        expect(screen.getByText('341.784.859')).toBeInTheDocument();
        expect(screen.getByText('84.780 US$')).toBeInTheDocument();
        expect(container.textContent).toContain('Estimación de 2025');
        expect(container.textContent).toContain('personas (estimación ACS 1 año)');
        expect(container.textContent).toContain('dólares al año (mediana de hogares)');
        expect(container.textContent).toContain('Dataset actualizado: FECHA 2026-03-19');
        const links = screen.getAllByRole('link', { name: 'Fuente: US Census Bureau (ACS 1-year)' });
        expect(links).toHaveLength(2);
        expect(links[0]).toHaveAttribute('href', base.fuente_url);
    });
    it('muestra verbatim el disclaimer exigido por los términos del Census', () => {
        view(data(poblacion()));
        expect(screen.getByText(DISCLAIMER)).toBeInTheDocument();
    });
    it('sin valor: avisa y no inventa cifra', () => {
        view(data(poblacion({ valor: null, estado: 'sin_datos', aviso: 'x' })));
        expect(screen.queryByText('341.784.859')).toBeNull();
        expect(screen.getByText(t('calendar.macro.censusNoValue'))).toBeInTheDocument();
    });
    it('no_disponible: aviso sin cifra', () => {
        view(data(poblacion({ valor: null, periodo: null, estado: 'no_disponible', aviso: 'x' })));
        expect(screen.getByText(t('calendar.macro.censusUnavailable'))).toBeInTheDocument();
    });
    it('desfasado: muestra la cifra con aviso ambar', () => {
        view(data(poblacion({ estado: 'desfasado', aviso: 'x' })));
        openInfoTips();
        expect(screen.getByText('341.784.859')).toBeInTheDocument();
        expect(screen.getByRole('status').textContent).toContain('desfasado');
    });
    it('data null: mensaje de no disponible', () => {
        view(null);
        expect(screen.getByRole('status').textContent).toBe(t('calendar.macro.censusUnavailable'));
    });
});
