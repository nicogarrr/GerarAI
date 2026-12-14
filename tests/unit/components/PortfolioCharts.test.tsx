import React, { type ComponentProps, type ReactElement, type ReactNode } from 'react';
import { render } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

// Props que el gráfico pasa a cada pieza de recharts (mockeada abajo).
type CapturedTooltip = { formatter: (value: number) => [string, string]; content: ReactElement<{ currency?: string }> };
type Captured = {
    tooltip: CapturedTooltip | null;
    area: { stroke?: string } | null;
    stops: string[];
    cells: Array<{ fill?: string }>;
    pie: { nameKey?: string; children?: ReactNode } | null;
};

const cap = vi.hoisted((): Captured => ({ tooltip: null, area: null, stops: [], cells: [], pie: null }));

vi.mock('recharts', () => {
    const P = ({ children }: { children?: ReactNode }) => <div>{children}</div>;
    return {
        ResponsiveContainer: P,
        AreaChart: P,
        PieChart: P,
        XAxis: () => null,
        YAxis: () => null,
        Tooltip: (p: CapturedTooltip) => { cap.tooltip = p; return null; },
        Area: (p: { stroke?: string }) => { cap.area = p; return null; },
        Pie: (p: { nameKey?: string; children?: ReactNode }) => { cap.pie = p; return <div>{p.children}</div>; },
        Cell: (p: { fill?: string }) => { cap.cells.push(p); return null; },
    };
});

import PortfolioNavChart from '@/components/portfolio/PortfolioNavChart';
import PortfolioAllocationChart, { COLORS } from '@/components/portfolio/PortfolioAllocationChart';

describe('PortfolioNavChart', () => {
    const data = [{ date: '2026-01-01', value: 100 }, { date: '2026-01-02', value: 110 }];

    it.each([
        { values: [100, 80, 110], color: '#14b8a6' },
        { values: [100, 120, 90], color: '#ef4444' },
        { values: [0, 5], color: '#14b8a6' },
        { values: [5, 0], color: '#ef4444' },
        { values: [100, 120, 100], color: '#a1a1aa' },
        { values: [100], color: '#a1a1aa' },
        { values: [], color: '#a1a1aa' },
    ])('usa solo los extremos visibles: $values → $color', ({ values, color }) => {
        const series = values.map((value, i) => ({ date: '2026-01-0' + (i + 1), value }));
        const { queryByText } = render(<PortfolioNavChart data={series} />);
        expect(cap.area?.stroke).toBe(color);
        if (series.length < 2) expect(queryByText(/^(Sube|Baja|Sin cambio)$/)).toBeNull();
    });

    it('el tooltip formatea el valor en la divisa base indicada', () => {
        render(<PortfolioNavChart data={data} currency="EUR" />);
        const [text, label] = cap.tooltip!.formatter(1234.5);
        expect(text).toMatch(/1\.234,50\s?€/);
        expect(label).toBe('Valor');
    });

    it('por defecto formatea en USD', () => {
        render(<PortfolioNavChart data={data} />);
        expect(cap.tooltip!.formatter(10)[0]).toContain('$');
    });
});

describe('PortfolioAllocationChart', () => {
    it('una celda por posicion y colores cíclicos al superar la paleta', () => {
        cap.cells = [];
        const n = COLORS.length + 2;
        const chartData = Array.from({ length: n }, (_, i) => ({ symbol: `S${i}`, value: i + 1 })) as ComponentProps<typeof PortfolioAllocationChart>['chartData'];
        render(<PortfolioAllocationChart chartData={chartData} currency="EUR" />);
        expect(cap.cells).toHaveLength(n);
        expect(cap.cells[COLORS.length].fill).toBe(COLORS[0]);
        expect(cap.cells[COLORS.length + 1].fill).toBe(COLORS[1]);
        expect(cap.pie?.nameKey).toBe('symbol');
        expect(cap.tooltip?.content.props.currency).toBe('EUR');
    });

    it('sin datos no renderiza celdas', () => {
        cap.cells = [];
        render(<PortfolioAllocationChart chartData={[]} />);
        expect(cap.cells).toHaveLength(0);
    });
});
