import React, { type ReactNode } from 'react';
import { render } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

// Props que el gráfico pasa a cada pieza de recharts (mockeada abajo).
type CapturedTooltip = { formatter: (value: number) => [string, string] };
type Captured = {
    tooltip: CapturedTooltip | null;
    area: { stroke?: string } | null;
    stops: string[];
};

const cap = vi.hoisted((): Captured => ({ tooltip: null, area: null, stops: [] }));

vi.mock('recharts', () => {
    const P = ({ children }: { children?: ReactNode }) => <div>{children}</div>;
    return {
        ResponsiveContainer: P,
        AreaChart: P,
        XAxis: () => null,
        YAxis: () => null,
        Tooltip: (p: CapturedTooltip) => { cap.tooltip = p; return null; },
        Area: (p: { stroke?: string }) => { cap.area = p; return null; },
    };
});

import PortfolioNavChart from '@/components/portfolio/PortfolioNavChart';

describe('PortfolioNavChart', () => {
    const data = [{ date: '2026-01-01', value: 100 }, { date: '2026-01-02', value: 110 }];

    // Los colores salen del token resuelto (lib/charts/chart-colors): jsdom
    // serializa el computado como rgb(), equivalencias de los hex anteriores.
    it.each([
        { values: [100, 80, 110], color: 'rgb(20, 184, 166)' },
        { values: [100, 120, 90], color: 'rgb(239, 68, 68)' },
        { values: [0, 5], color: 'rgb(20, 184, 166)' },
        { values: [5, 0], color: 'rgb(239, 68, 68)' },
        { values: [100, 120, 100], color: 'rgb(161, 161, 170)' },
        { values: [100], color: 'rgb(161, 161, 170)' },
        { values: [], color: 'rgb(161, 161, 170)' },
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
