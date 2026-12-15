import { describe, expect, it } from 'vitest';

import { analystTargetExtremeSide, analystUpsidePct, periodReturnPct, rangeDistances, rangeInPriceUnit } from '@/lib/watchlist/performance';

describe('periodReturnPct', () => {
    it('conserva la rentabilidad calculada por cierres', () => {
        expect(periodReturnPct(12.34)).toBe(12.34);
        expect(periodReturnPct(-8.1)).toBe(-8.1);
        expect(periodReturnPct(0)).toBe(0);
    });

    it('por debajo de -100 % es imposible en largo: N/D, no un -150 %', () => {
        expect(periodReturnPct(-100)).toBe(-100);
        expect(periodReturnPct(-100.1)).toBeNull();
        expect(periodReturnPct(-999)).toBeNull();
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

    it('precio incomparable con el rango (unidad mezclada) es N/D, no -99 %', () => {
        const empty = { fromHighPct: null, fromLowPct: null, positionPct: null };
        expect(rangeDistances(1, 50, 100)).toEqual(empty);
        expect(rangeDistances(600, 50, 100)).toEqual(empty);
        expect(rangeDistances(10, 50, 100).positionPct).toBe(0);
        expect(rangeDistances(500, 50, 100).positionPct).toBe(100);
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

    it('fuera de la banda de cordura 0,2x-5x se suprime el % (unidad mezclada)', () => {
        expect(analystUpsidePct(500, 100)).toBeCloseTo(400, 10);
        expect(analystUpsidePct(501, 100)).toBeNull();
        expect(analystUpsidePct(20, 100)).toBeCloseTo(-80, 10);
        expect(analystUpsidePct(19, 100)).toBeNull();
        // El caso peniques/libras: objetivo 5.020 frente a precio 45,15.
        expect(analystUpsidePct(5020, 45.15)).toBeNull();
    });

    it('sin objetivo o sin precio no hay potencial', () => {
        expect(analystUpsidePct(null, 100)).toBeNull();
        expect(analystUpsidePct(100, null)).toBeNull();
        expect(analystUpsidePct(100, 0)).toBeNull();
        expect(analystUpsidePct(0, 100)).toBeNull();
    });
});

describe('analystTargetExtremeSide', () => {
  it('fuera de 0,2x-5x capa por lado; dentro y en el borde, cifra normal', () => {
    expect(analystTargetExtremeSide(2700, 100)).toBe('above');
    expect(analystTargetExtremeSide(8, 100)).toBe('below');
    expect(analystTargetExtremeSide(500, 100)).toBeNull();
    expect(analystTargetExtremeSide(20, 100)).toBeNull();
    expect(analystTargetExtremeSide(110, 100)).toBeNull();
    expect(analystTargetExtremeSide(null, 100)).toBeNull();
    expect(analystTargetExtremeSide(110, null)).toBeNull();
  });
});

describe('rangeInPriceUnit', () => {
    it('CGEO.L: extremos en peniques (GBX) con precio en libras dan distancias reales, no -99 %', () => {
        const range = rangeInPriceUnit(2850, 5020, 'GBX', 'GBP');
        expect(range.low).toBeCloseTo(28.5, 6);
        expect(range.high).toBeCloseTo(50.2, 6);
        const out = rangeDistances(45.15, range.low, range.high);
        expect(out.fromHighPct).toBeCloseTo(-10.06, 1);
        expect(out.fromLowPct).toBeCloseTo(58.4, 1);
    });
    it('sin unidad declarada o misma divisa mayor conserva los valores', () => {
        expect(rangeInPriceUnit(10, 20, null, 'USD')).toEqual({ low: 10, high: 20 });
        expect(rangeInPriceUnit(10, 20, 'USD', 'USD')).toEqual({ low: 10, high: 20 });
        expect(rangeInPriceUnit(10, 20, 'USD', null)).toEqual({ low: 10, high: 20 });
    });
    it('divisas distintas, unidad desconocida o subunidad sin divisa de fila son N/D', () => {
        expect(rangeInPriceUnit(10, 20, 'EUR', 'USD')).toEqual({ low: null, high: null });
        expect(rangeInPriceUnit(10, 20, 'XX', 'USD')).toEqual({ low: null, high: null });
        expect(rangeInPriceUnit(1000, 2000, 'GBX', null)).toEqual({ low: null, high: null });
    });
    it('huecos y no finitos no se inventan', () => {
        expect(rangeInPriceUnit(null, Number.NaN, 'GBX', 'GBP')).toEqual({ low: null, high: null });
    });
    it('subunidad GBp con fila también en GBp no reescala', () => {
        expect(rangeInPriceUnit(2850, 5020, 'GBX', 'GBX')).toEqual({ low: 2850, high: 5020 });
    });
});
