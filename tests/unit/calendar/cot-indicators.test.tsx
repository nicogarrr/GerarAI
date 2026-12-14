import { render, screen } from '@testing-library/react';
import { openInfoTips } from './info-tips';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ usePathname: () => '/macro-calendar' }));

import { CotSection, cotDateLabel } from '@/components/calendar/CotIndicators';
import type { CotIndicator, CotIndicatorsResult } from '@/lib/actions/macro-calendar.actions';
import { t } from '@/lib/i18n/t';

const base = {
    fuente: 'CFTC' as const,
    fuente_url: 'https://www.cftc.gov/MarketReports/CommitmentsofTraders/index.htm',
    territorio: 'CHICAGO MERCANTILE EXCHANGE',
    actualizado: null,
    unidad: 'x',
    aviso: null,
    largos: 282034,
    cortos: 305196,
    interes_abierto: 2130421,
    variacion_semanal: 9874,
};
const sp500 = (over: Partial<CotIndicator> = {}): CotIndicator => ({
    ...base, id: 'sp500', nombre: 'x', valor: -23162, periodo: '2026-12-01', periodo_texto: 'x', estado: 'ok', ...over,
});
const oro = (over: Partial<CotIndicator> = {}): CotIndicator => ({
    ...base, id: 'oro', nombre: 'x', valor: 151238, periodo: '2026-12-01', periodo_texto: 'x', estado: 'ok', ...over,
});
const data = (...indicators: CotIndicator[]): CotIndicatorsResult => ({ status: 'ok', indicators });
const fmt = (v: number) => v.toLocaleString('es-ES');
const view = (d: CotIndicatorsResult | null) => render(<CotSection data={d} formatValue={fmt} />);

describe('CotSection', () => {
    it('neta con signo, desglose, variacion, fuente y fecha del informe visibles en español', () => {
        const { container } = view(data(sp500(), oro()));
        expect(screen.getByText('-23.162 contratos')).toBeInTheDocument();
        expect(screen.getByText('+151.238 contratos')).toBeInTheDocument();
        expect(container.textContent).toContain('Posiciones del 1 de diciembre de 2026');
        expect(container.textContent).toContain('Largos 282.034 · Cortos 305.196 · Interés abierto 2.130.421');
        expect(container.textContent).toContain('Variación semanal +9874');
        const links = screen.getAllByRole('link', { name: 'Fuente: CFTC (informe COT, solo futuros)' });
        expect(links).toHaveLength(2);
        expect(links[0]).toHaveAttribute('href', base.fuente_url);
        expect(screen.queryByRole('status')).toBeNull();
    });
    it('la nota explica que es el informe COT semanal y como se calcula la neta', () => {
        view(data(sp500()));
        openInfoTips();
        expect(screen.getByText(t('calendar.macro.cotNote'))).toBeInTheDocument();
    });
    it('desfasado: la cifra sale con su fecha y un aviso, no escondida', () => {
        view(data(sp500({ estado: 'desfasado', periodo: '2026-11-03' })));
        openInfoTips();
        expect(screen.getByText('-23.162 contratos')).toBeInTheDocument();
        expect(screen.getByRole('status').textContent).toMatch(/^Dato desfasado: .+\.$/);
    });
    it('sin_datos: ninguna neta, aviso', () => {
        view(data(sp500({ estado: 'sin_datos', valor: null, periodo: null, largos: 282034, cortos: null })));
        expect(screen.queryByText(/contratos$/)).toBeNull();
        expect(screen.getByText(t('calendar.macro.cotNoValue'))).toBeInTheDocument();
    });
    it('sin variacion disponible no se inventa una', () => {
        const { container } = view(data(sp500({ variacion_semanal: null })));
        expect(container.textContent).not.toContain('Variación semanal');
    });
    it('un estado sin valor nunca pinta la neta aunque el backend la enviase', () => {
        view(data(sp500({ estado: 'sin_datos', valor: -23162, periodo: '2026-12-01' })));
        expect(screen.queryByText('-23.162 contratos')).toBeNull();
    });
    it('respuesta sin indicadores: aviso, no una lista vacia muda', () => {
        view({ status: 'unavailable', indicators: [] });
        expect(screen.getByRole('status')).toHaveTextContent(t('calendar.macro.cotUnavailable'));
    });
    it('datos null (peticion fallida): bloque con aviso, sin cifras', () => {
        view(null);
        expect(screen.getByRole('status')).toHaveTextContent(t('calendar.macro.cotUnavailable'));
        expect(screen.queryByText(/contratos$/)).toBeNull();
    });
});

describe('cotDateLabel', () => {
    it('convierte la fecha del informe a fecha larga local', () => {
        expect(cotDateLabel('2026-12-01', 'es')).toBe('1 de diciembre de 2026');
    });
    it('un formato distinto se devuelve tal cual', () => {
        expect(cotDateLabel('2026-W49', 'es')).toBe('2026-W49');
    });
});
