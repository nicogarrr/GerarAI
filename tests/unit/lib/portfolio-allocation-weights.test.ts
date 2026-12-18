import { describe, expect, it } from 'vitest';

import {
    allocationWeightByHolding,
    allocationWeightBySymbol,
    buildAllocationSlices,
    topHoldingsByWeight,
    valuedOpenHoldings,
    type WeightHolding,
} from '@/lib/portfolio-allocation';

/**
 * Reconciliación de pesos Inicio = Cartera = ficha = watchlist.
 *
 * El peso entre posiciones es UNA métrica (valor / bruto Σ|posición| de
 * las posiciones abiertas valoradas), pero cada superficie filtraba el
 * subconjunto a su manera: Cartera excluía la fila cerrada con valor
 * rancio y Inicio/ficha/watchlist la incluían en el denominador; el
 * badge de watchlist y el mapa de Inicio guardaban solo la última fila
 * de un símbolo repetido mientras la ficha sumaba todas.
 */
const holding = (partial: Partial<WeightHolding> & { symbol: string }): WeightHolding => ({
    value: null,
    gain: null,
    gainPercent: null,
    quantity: 1,
    valueMissing: false,
    valuationHold: null,
    ...partial,
});

describe('valuedOpenHoldings: subconjunto canónico del peso', () => {
    it('excluye cerradas (cantidad 0), sin valor y en suspensión; el corto entra', () => {
        const rows = [
            holding({ symbol: 'A', value: 600 }),
            holding({ symbol: 'CERRADA', value: 1000, quantity: 0 }),
            holding({ symbol: 'SINVALOR', value: null, valueMissing: true }),
            holding({ symbol: 'SUSPENDIDA', value: 500, valuationHold: { reason: 'x' } }),
            holding({ symbol: 'CORTO', value: -200, quantity: -3 }),
        ];
        expect(valuedOpenHoldings(rows).map((row) => row.symbol)).toEqual(['A', 'CORTO']);
    });
});

describe('allocationWeightByHolding: peso por fila, misma cifra en Inicio y Cartera', () => {
    it('la cerrada rancia no diluye: 600/400 con cerrada de 1.000 pesa 60/40, no 30/20', () => {
        const a = holding({ symbol: 'A', value: 600 });
        const b = holding({ symbol: 'B', value: 400 });
        const closed = holding({ symbol: 'CERRADA', value: 1000, quantity: 0 });
        const weights = allocationWeightByHolding([a, b, closed]);
        expect(weights.get(a)).toBe(60);
        expect(weights.get(b)).toBe(40);
        expect(weights.has(closed)).toBe(false);
        // Y coincide con el donut de Cartera sobre el mismo subconjunto.
        const slices = buildAllocationSlices(valuedOpenHoldings([a, b, closed]));
        expect(slices.find((slice) => slice.symbol === 'A')?.percentage).toBe(weights.get(a));
    });

    it('símbolo repetido en dos carteras: cada fila su peso (30 y 10), ninguna pisa a la otra', () => {
        const bn1 = holding({ symbol: 'BN', value: 300 });
        const bn2 = holding({ symbol: 'BN', value: 100 });
        const other = holding({ symbol: 'OTRA', value: 600 });
        const weights = allocationWeightByHolding([bn1, bn2, other]);
        expect(weights.get(bn1)).toBe(30);
        expect(weights.get(bn2)).toBe(10);
        expect(weights.get(other)).toBe(60);
    });

    it('corto en base bruta: largo 150 + corto −50 → 75/−25 en todas las superficies', () => {
        const long = holding({ symbol: 'LARGO', value: 150 });
        const short = holding({ symbol: 'CORTO', value: -50, quantity: -1 });
        const weights = allocationWeightByHolding([long, short]);
        expect(weights.get(long)).toBe(75);
        expect(weights.get(short)).toBe(-25);
    });

    it('sin bruto no hay peso inventado', () => {
        const zero = holding({ symbol: 'A', value: 0 });
        expect(allocationWeightByHolding([zero]).size).toBe(0);
        expect(allocationWeightByHolding([]).size).toBe(0);
    });
});

describe('allocationWeightBySymbol: peso por empresa, misma cifra en ficha y watchlist', () => {
    it('suma las filas del símbolo: BN 300 + 100 de 1.000 pesa 40, no 10', () => {
        const rows = [
            holding({ symbol: 'BN', value: 300 }),
            holding({ symbol: 'bn', value: 100 }),
            holding({ symbol: 'OTRA', value: 600 }),
            holding({ symbol: 'CERRADA', value: 1000, quantity: 0 }),
        ];
        const weights = allocationWeightBySymbol(rows);
        expect(weights.get('BN')).toBe(40);
        expect(weights.get('OTRA')).toBe(60);
        expect(weights.has('CERRADA')).toBe(false);
        // Las magnitudes por símbolo suman 100 (sin cortos).
        expect([...weights.values()].reduce((sum, value) => sum + value, 0)).toBe(100);
    });
});

describe('topHoldingsByWeight: el recorte de Inicio ordena por peso, como Cartera', () => {
    it('la posición pesada encabeza aunque otra pequeña gane mucho más', () => {
        const rows = [
            holding({ symbol: 'PEQUENA', value: 50, gainPercent: 300 }),
            holding({ symbol: 'GRANDE', value: 700, gainPercent: 2 }),
            holding({ symbol: 'MEDIANA', value: 250, gainPercent: -40 }),
        ];
        expect(topHoldingsByWeight(rows, 2).map((row) => row.symbol)).toEqual(['GRANDE', 'MEDIANA']);
        // Mismo orden que el reparto de Cartera sobre el subconjunto canónico.
        expect(topHoldingsByWeight(rows, 3).map((row) => row.symbol))
            .toEqual(buildAllocationSlices(valuedOpenHoldings(rows)).map((slice) => slice.symbol));
    });

    it('el corto pesa por magnitud y sin peso canónico va tras las valoradas', () => {
        const rows = [
            holding({ symbol: 'SUSPENDIDA', value: 900, valuationHold: { reason: 'x' } }),
            holding({ symbol: 'LARGO', value: 100 }),
            holding({ symbol: 'CORTO', value: -300, quantity: -2 }),
            holding({ symbol: 'CERRADA', value: 800, quantity: 0 }),
        ];
        expect(topHoldingsByWeight(rows, 4).map((row) => row.symbol))
            .toEqual(['CORTO', 'LARGO', 'SUSPENDIDA', 'CERRADA']);
    });

    it('símbolo repetido: cada fila compite con su peso y el empate es determinista', () => {
        const rows = [
            holding({ symbol: 'BN', value: 100 }),
            holding({ symbol: 'AAA', value: 300 }),
            holding({ symbol: 'BN', value: 300 }),
        ];
        expect(topHoldingsByWeight(rows, 3).map((row) => `${row.symbol}:${row.value}`))
            .toEqual(['AAA:300', 'BN:300', 'BN:100']);
        expect(topHoldingsByWeight(rows, 0)).toEqual([]);
    });
});
