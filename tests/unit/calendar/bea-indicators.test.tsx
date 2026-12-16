import { render, screen } from '@testing-library/react';
import { openInfoTips } from './info-tips';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ usePathname: () => '/macro-calendar' }));

import { BeaSection, beaPeriodLabel } from '@/components/calendar/BeaIndicators';
import type { BeaIndicator, BeaIndicatorsResult } from '@/lib/actions/macro-calendar.actions';
import { t } from '@/lib/i18n/t';
import { createTranslator } from '@/lib/i18n/translate';

const base = {
    fuente: 'BEA' as const,
    fuente_url: 'https://apps.bea.gov/api/signup/',
    territorio: 'Estados Unidos',
    actualizado: '2026-11-25',
    unidad: 'x',
    aviso: null,
};
const varPib = (over: Partial<BeaIndicator> = {}): BeaIndicator => ({
    ...base, id: 'pib_usa_var', nombre: 'x', valor: 4.3, periodo: '2026-Q3', periodo_texto: 'x', estado: 'ok', ...over,
});
const nivelPib = (over: Partial<BeaIndicator> = {}): BeaIndicator => ({
    ...base, id: 'pib_usa_nivel', nombre: 'x', valor: 33056203, periodo: '2026-Q3', periodo_texto: 'x', estado: 'ok', ...over,
});
const data = (...indicators: BeaIndicator[]): BeaIndicatorsResult => ({ status: 'ok', indicators });
const view = (d: BeaIndicatorsResult | null, locale: 'es' | 'en' = 'es') =>
    render(<BeaSection data={d} ti={createTranslator(locale)}
        formatValue={(v) => v.toFixed(1).replace('.', ',')}
        formatLevel={(v) => v.toLocaleString('es-ES')}
        formatDate={(iso) => `FECHA ${iso}`} />);

describe('BeaSection', () => {
    it.each([
        ['es', 'GerarAI aún no ha configurado la conexión con esta fuente. No se muestra ninguna cifra.'],
        ['en', 'GerarAI has not set up the connection to this source yet. No figure is shown.'],
    ] as const)('avisa del motivo tipado sin renderizar el aviso del servidor (%s)', (locale, expected) => {
        const missing = varPib({ estado: 'no_disponible', valor: null, periodo: null, aviso: 'RAW_INTERNAL_DETAIL' });
        const { container } = view({ ...data(missing), status: 'unavailable', reason_code: 'source_not_configured' }, locale);
        expect(screen.getByRole('status')).toHaveTextContent(expected);
        expect(screen.queryByRole('list')).toBeNull();
        expect(container).not.toHaveTextContent('RAW_INTERNAL_DETAIL');
    });

    it('un código desconocido no inventa la causa ni muestra el aviso del servidor', () => {
        const missing = varPib({ estado: 'no_disponible', valor: null, periodo: null, aviso: 'RAW_INTERNAL_DETAIL' });
        const { container } = view({ ...data(missing), status: 'unavailable', reason_code: 'unexpected' });
        expect(screen.getByRole('status')).toHaveTextContent(t('calendar.macro.beaUnavailable'));
        expect(container).not.toHaveTextContent('RAW_INTERNAL_DETAIL');
    });

    it('cifras con unidad, periodo, fuente y fecha de revision visibles en español', () => {
        const { container } = view(data(varPib(), nivelPib()));
        expect(screen.getByText('4,3 %')).toBeInTheDocument();
        expect(screen.getByText('33.056.203')).toBeInTheDocument();
        expect(container.textContent).toContain('Dato del 3.º trimestre de 2026');
        expect(container.textContent).toContain('% (PIB real, tasa anualizada)');
        expect(container.textContent).toContain('millones de dólares corrientes');
        expect(container.textContent).toContain('Última revisión de la tabla: FECHA 2026-11-25');
        const links = screen.getAllByRole('link', { name: 'Fuente: BEA (NIPA)' });
        expect(links).toHaveLength(2);
        expect(links[0]).toHaveAttribute('href', base.fuente_url);
        expect(screen.queryByRole('status')).toBeNull();
    });
    it('la nota dice que el nivel va en millones de dolares y que la BEA revisa', () => {
        view(data(varPib()));
        openInfoTips();
        const nota = screen.getByText(t('calendar.macro.beaNote'));
        expect(nota.textContent).toContain('millones de dólares corrientes');
        expect(nota.textContent).toContain('revisa');
    });
    it('desfasado: la cifra sale con su periodo y un aviso, no escondida', () => {
        view(data(varPib({ estado: 'desfasado', periodo: '2026-Q1' })));
        openInfoTips();
        expect(screen.getByText('4,3 %')).toBeInTheDocument();
        expect(screen.getByRole('status').textContent).toMatch(/^Dato desfasado: .+\.$/);
    });
    it('sin_datos: ninguna cifra, aviso', () => {
        view(data(varPib({ estado: 'sin_datos', valor: null, periodo: null })));
        expect(screen.queryByText(/%$/)).toBeNull();
        expect(screen.getByText(t('calendar.macro.beaNoValue'))).toBeInTheDocument();
    });
    it('sin fecha de revision no se inventa una', () => {
        const { container } = view(data(varPib({ actualizado: null })));
        expect(container.textContent).not.toContain('Última revisión');
    });
    it('un estado sin valor nunca pinta la cifra aunque el backend la enviase', () => {
        view(data(varPib({ estado: 'sin_datos', valor: 4.3, periodo: '2026-Q3' })));
        expect(screen.queryByText('4,3 %')).toBeNull();
    });
    it('respuesta sin indicadores: aviso, no una lista vacia muda', () => {
        view({ status: 'unavailable', indicators: [] });
        expect(screen.getByRole('status')).toHaveTextContent(t('calendar.macro.beaUnavailable'));
    });
    it('datos null (peticion fallida): bloque con aviso, sin cifras', () => {
        view(null);
        expect(screen.getByRole('status')).toHaveTextContent(t('calendar.macro.beaUnavailable'));
        expect(screen.queryByText(/%$/)).toBeNull();
    });
});

describe('beaPeriodLabel', () => {
    it('convierte el trimestre al formato local', () => {
        expect(beaPeriodLabel('2026-Q3', t)).toBe('3.º trimestre de 2026');
    });
    it('un formato distinto se devuelve tal cual', () => {
        expect(beaPeriodLabel('2024', t)).toBe('2024');
    });
});
