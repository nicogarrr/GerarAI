import { describe, expect, it } from 'vitest';
import { buildFundamentalOverlay, seriesCagr, priorCalendarYearPrices } from '@/lib/research/fundamental-overlay';
import type { TerminalPoint } from '@/lib/research/terminal-summary';

const observed = (year: number, value: number) => ({ year, value, observedDate: `${year}-12-31` });
const point = (year: number, value: number, unit = 'USD'): TerminalPoint => ({
    period: `${year}-12-31:FY`, value, unit, status: 'reported', segment: 'consolidated',
});

describe('overlay fundamental', () => {
    it('rebasa cada serie a 100 y calcula CAGR por serie', () => {
        const series = buildFundamentalOverlay([
            { metric: 'revenue', series: [point(2020, 100), point(2024, 200)] },
            { metric: 'free_cash_flow', series: [point(2020, 10), point(2024, 40)] },
        ], [observed(2020, 50), observed(2024, 100)]);
        expect(series.map((row) => row.id)).toEqual(['price', 'revenue', 'fcf']);
        expect(series[1].points[0].indexed).toBe(100);
        expect(series[1].points[1].indexed).toBe(200);
        expect(series[1].cagr).toBeCloseTo(18.92, 1);
        expect(series[2].cagr).toBeCloseTo(41.42, 1);
    });

    it('margen en puntos porcentuales, no en tasa compuesta', () => {
        const series = buildFundamentalOverlay([
            { metric: 'fcf_margin', series: [point(2020, 0.2, 'decimal'), point(2024, 0.35, 'decimal')] },
        ], [observed(2020, 40), observed(2022, 30), observed(2024, 120)]);
        const margin = series.find((row) => row.id === 'margin');
        expect(margin?.cagr).toBeNull();
        expect(margin?.ppChange).toBeCloseTo(15);
    });

    it('no mezcla el cierre de diciembre con BPA de un ejercicio que termina en junio', () => {
        const series = buildFundamentalOverlay([
            { metric: 'eps_diluted', series: [2024, 2025].map((year) => ({ ...point(year, 2), period: `${year}-06-30:FY` })) },
            { metric: 'revenue', series: [point(2024, 100), point(2025, 200)] },
        ], [observed(2024, 80), observed(2025, 120)]);
        expect(series.map(({ id }) => id)).toEqual(['price', 'revenue']);
    });

    it('sin una base verificable de ajuste tampoco calcula PER cuando coinciden la fecha y la divisa', () => {
        const series = buildFundamentalOverlay([
            { metric: 'eps_diluted', series: [point(2024, 2, 'USD/shares'), point(2025, 2, 'USD/shares')] },
        ], [observed(2024, 80), observed(2025, 120)]);
        expect(series.map(({ id }) => id)).toEqual(['price']);
    });

    it('no toma julio del año en curso ni una fecha imposible como cierre anual', () => {
        const bars = [
            { date: '2024-12-31', close: 80 }, { date: '2025-13-01', close: 140 },
            { date: '2023-02-30', close: 150 },
            { date: '2025-10-30', close: 100 }, { date: '2026-07-10', close: 130 },
        ];
        const selected = priorCalendarYearPrices(bars, new Date('2026-07-11T12:00:00Z'));
        expect(selected).toEqual([
            observed(2024, 80), { year: 2025, observedDate: '2025-10-30', value: 100 },
        ]);
    });

    it('sin dos ejercicios no hay serie y el CAGR exige extremos positivos', () => {
        expect(buildFundamentalOverlay([{ metric: 'revenue', series: [point(2024, 100)] }], [])).toEqual([]);
        expect(seriesCagr([{ year: 2020, value: -5 }, { year: 2024, value: 10 }])).toBeNull();
        expect(priorCalendarYearPrices([
            { date: '2024-06-01', close: 10 }, { date: '2024-12-31', close: 12 }, { date: '2023-12-29', close: 8 },
        ], new Date('2025-01-01T00:00:00Z'))).toEqual([{ year: 2023, observedDate: '2023-12-29', value: 8 }, observed(2024, 12)]);
    });
});
