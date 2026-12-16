import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

// Recharts no pinta los ticks de los ejes en jsdom (los grupos salen vacios:
// no hay medicion de texto), asi que el contrato del componente con los ejes
// se comprueba capturando las props que les pasa.
type Dimensions = { width: number; height: number };
const captured: { initial?: Dimensions; margin?: { top?: number; left?: number }; yAxis?: { width?: string | number; hide?: boolean; ticks?: number[]; tickFormatter?: (v: number) => string }; yDomain?: unknown; xTick?: { fill?: string; fontSize?: number } } = {};

vi.mock('recharts', () => ({
    ResponsiveContainer: ({ children, initialDimension }: { children?: React.ReactNode; initialDimension?: Dimensions }) => {
        captured.initial = initialDimension;
        return <div>{children}</div>;
    },
    AreaChart: ({ children, margin }: { children?: React.ReactNode; margin?: typeof captured.margin }) => {
        captured.margin = margin;
        return <div>{children}</div>;
    },
    Area: () => null,
    Tooltip: () => null,
    XAxis: (props: { tick?: { fill?: string; fontSize?: number } }) => {
        captured.xTick = props.tick;
        return null;
    },
    YAxis: (props: { domain?: unknown } & typeof captured.yAxis) => {
        captured.yAxis = props;
        captured.yDomain = props.domain;
        return null;
    },
}));

import PortfolioNavChart from '@/components/portfolio/PortfolioNavChart';
import { navYDomain } from '@/lib/portfolio/nav-domain';
import { LocaleProvider } from '@/lib/i18n/client';

const data = [
    { date: '2026-10-01', value: 100_000 },
    { date: '2026-10-02', value: 101_500 },
    { date: '2026-10-03', value: 99_800 },
];

describe('PortfolioNavChart (ejes)', () => {
    it.each([['es', '31 dic 2026', '2 ene 2027', 'Ver tabla'], ['en', 'Dec 31, 2026', 'Jan 2, 2027', 'Show table']] as const)(
        'CF-11: resumen accesible y tabla dan la misma fecha localizada en %s', (locale, first, last, toggle) => {
            render(<LocaleProvider locale={locale}><PortfolioNavChart data={[{ date: '2026-12-31', value: 100 }, { date: '2027-01-02', value: 110 }]} currency="EUR" /></LocaleProvider>);
            const chart = screen.getByRole('img');
            expect(chart.getAttribute('aria-label')).toContain(first);
            expect(chart.getAttribute('aria-label')).toContain(last);
            fireEvent.click(screen.getByRole('button', { name: toggle }));
            expect(screen.getByRole('rowheader', { name: first })).toBeInTheDocument();
            expect(screen.getByRole('rowheader', { name: last })).toBeInTheDocument();
            expect(screen.getByRole('table')).not.toHaveTextContent('2026-12-31');
        },
    );

    it('con medición real evita calibrar los rótulos del eje Y en una anchura ficticia', () => {
        vi.stubGlobal('ResizeObserver', class {});
        try {
            render(<PortfolioNavChart data={data} currency="EUR" />);
            expect(captured.initial).toBeUndefined();
            expect(captured.yAxis?.width).toBe('auto');
            // Espacio para el máximo y los millares con texto al 150 %.
            expect(captured.margin?.top).toBeGreaterThanOrEqual(12);
            expect(captured.margin?.left).toBeGreaterThanOrEqual(8);
        } finally {
            vi.unstubAllGlobals();
        }
    });

    it('sin ResizeObserver conserva una caja inicial positiva', () => {
        vi.stubGlobal('ResizeObserver', undefined);
        try {
            render(<PortfolioNavChart data={data} currency="EUR" />);
            expect(captured.initial?.width).toBeGreaterThan(0);
            expect(captured.initial?.height).toBeGreaterThan(0);
        } finally {
            vi.unstubAllGlobals();
        }
    });

    it('el eje Y usa el dominio proporcional de navYDomain, no 50 EUR fijos', () => {
        render(<PortfolioNavChart data={data} />);
        // Antes: ['dataMin - 50', 'dataMax + 50'] -> con NAV de ~100k la curva
        // llenaba todo el alto y una variacion del 1 % parecia un desplome.
        expect(captured.yDomain).toEqual(navYDomain([100_000, 101_500, 99_800]));
        expect(captured.yDomain).not.toEqual(['dataMin - 50', 'dataMax + 50']);
    });

    it('marca solo extremos observados en la divisa base, sin inventar escala en una serie plana', () => {
        render(<PortfolioNavChart data={data} currency="EUR" />);
        expect(captured.yAxis?.hide).not.toBe(true);
        expect(captured.yAxis?.ticks).toEqual([99_800, 101_500]);
        expect(captured.yAxis?.tickFormatter?.(99_800)).toMatch(/99\.800,00\s*€/);
        render(<PortfolioNavChart data={data.map(p => ({ ...p, value: 100 }))} currency="USD" />);
        expect(captured.yAxis?.ticks).toEqual([100]);
        expect(captured.yAxis?.tickFormatter?.(100)).toContain('$');
    });

    it('las etiquetas del eje X son legibles: tinta secundaria y al menos 11px', () => {
        render(<PortfolioNavChart data={data} />);
        // Antes #6b7280 a 10px: 3,9:1 sobre el fondo real del grafico
        // (#111111, medido en prod), bajo el AA 4,5:1. #a1a1aa es el
        // gray-500 de la paleta del repo (globals.css): 7,4:1.
        expect(captured.xTick?.fill).toBe('rgb(161, 161, 170)'); // chart-axis resuelto
        expect(captured.xTick?.fontSize).toBeGreaterThanOrEqual(11);
    });
});
