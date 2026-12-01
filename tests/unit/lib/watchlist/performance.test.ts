import { describe, expect, it } from 'vitest';

import { analystUpsidePct, periodReturnPct, rangeDistances } from '@/lib/watchlist/performance';

describe('periodReturnPct', () => {
    it('conserva la rentabilidad calculada por cierres', () => {
        expect(periodReturnPct(12.34)).toBe(12.34);
        expect(periodReturnPct(-8.1)).toBe(-8.1);
        expect(periodReturnPct(0)).toBe(0);
    });

    it('un hueco o un valor no finito es N/D, nunca 0', () => {
        expect(periodReturnPct(null)).toBeNull();
        expect(periodReturnPct(undefined)).toBeNull();
        expect(periodReturnPct(Number.NaN)).toBeNull();
        expect(periodReturnPct(Number.POSITIVE_INFINITY)).toBeNull();
    });
});

describe('rangeDistances', () => {
    it('calcula distancia al máximo, al mínimo y posición en el rango', () => {
        const out = rangeDistances(75, 50, 100);
        expect(out.fromHighPct).toBe(-25);
        expect(out.fromLowPct).toBe(50);
        expect(out.positionPct).toBe(50);
    });

    it('un precio por encima del máximo o por debajo del mínimo se acota en la posición', () => {
        expect(rangeDistances(120, 50, 100).positionPct).toBe(100);
        expect(rangeDistances(40, 50, 100).positionPct).toBe(0);
    });

    it('sin precio, mínimo o máximo no se inventa ninguna distancia', () => {
        expect(rangeDistances(null, 50, 100)).toEqual({ fromHighPct: null, fromLowPct: null, positionPct: null });
        expect(rangeDistances(75, null, 100)).toEqual({ fromHighPct: null, fromLowPct: null, positionPct: null });
        expect(rangeDistances(75, 50, 0)).toEqual({ fromHighPct: null, fromLowPct: null, positionPct: null });
    });

    it('un rango incoherente (máximo < mínimo) queda sin dato', () => {
        expect(rangeDistances(75, 100, 50)).toEqual({ fromHighPct: null, fromLowPct: null, positionPct: null });
    });

    it('rango plano: la posición es el máximo, las distancias siguen existiendo', () => {
        const out = rangeDistances(100, 100, 100);
        expect(out.positionPct).toBe(100);
        expect(out.fromHighPct).toBe(0);
        expect(out.fromLowPct).toBe(0);
    });
});

describe('analystUpsidePct', () => {
    it('objetivo por encima y por debajo del precio', () => {
        expect(analystUpsidePct(110, 100)).toBeCloseTo(10, 10);
        expect(analystUpsidePct(90, 100)).toBeCloseTo(-10, 10);
    });

    it('sin objetivo o sin precio no hay potencial', () => {
        expect(analystUpsidePct(null, 100)).toBeNull();
        expect(analystUpsidePct(100, null)).toBeNull();
        expect(analystUpsidePct(100, 0)).toBeNull();
        expect(analystUpsidePct(0, 100)).toBeNull();
    });
});
