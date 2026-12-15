import { describe, expect, it } from 'vitest';
import { buildFundamentalOverlay, seriesCagr, yearEndCloses } from '@/lib/research/fundamental-overlay';
import type { TerminalPoint } from '@/lib/research/terminal-summary';

const point = (year: number, value: number, unit = 'USD'): TerminalPoint => ({
    period: `${year}-12-31:FY`, value, unit, status: 'reported', segment: 'consolidated',
});

describe('overlay fundamental', () => {
    it('rebasa cada serie a 100 y calcula CAGR por serie', () => {
        const series = buildFundamentalOverlay([
            { metric: 'revenue', series: [point(2020, 100), point(2024, 200)] },
            { metric: 'free_cash_flow', series: [point(2020, 10), point(2024, 40)] },
        ], [{ year: 2020, value: 50 }, { year: 2024, value: 100 }]);
        expect(series.map((row) => row.id)).toEqual(['price', 'revenue', 'fcf']);
        expect(series[1].points[0].indexed).toBe(100);
        expect(series[1].points[1].indexed).toBe(200);
        expect(series[1].cagr).toBeCloseTo(18.92, 1);
        expect(series[2].cagr).toBeCloseTo(41.42, 1);
    });

    it('margen en puntos porcentuales y múltiplo PER derivado solo con BPA positivo', () => {
        const series = buildFundamentalOverlay([
            { metric: 'fcf_margin', series: [point(2020, 0.2, 'decimal'), point(2024, 0.35, 'decimal')] },
            { metric: 'eps_diluted', series: [point(2020, 2), point(2022, -1), point(2024, 4)] },
        ], [{ year: 2020, value: 40 }, { year: 2022, value: 30 }, { year: 2024, value: 120 }]);
        const margin = series.find((row) => row.id === 'margin');
        expect(margin?.cagr).toBeNull();
        expect(margin?.ppChange).toBeCloseTo(15);
        const multiple = series.find((row) => row.id === 'multiple');
        expect(multiple?.points.map((p) => p.value)).toEqual([20, 30]);
    });

    it('sin dos ejercicios no hay serie y el CAGR exige extremos positivos', () => {
        expect(buildFundamentalOverlay([{ metric: 'revenue', series: [point(2024, 100)] }], [])).toEqual([]);
        expect(seriesCagr([{ year: 2020, value: -5 }, { year: 2024, value: 10 }])).toBeNull();
        expect(yearEndCloses([
            { date: '2024-06-01', close: 10 }, { date: '2024-12-31', close: 12 }, { date: '2023-12-29', close: 8 },
        ])).toEqual([{ year: 2023, value: 8 }, { year: 2024, value: 12 }]);
    });
});
