import { describe, expect, it } from 'vitest';

import {
    analyzeStrategy,
    bearPutSpread,
    bullCallSpread,
    collar,
    coveredCall,
    holdingOptionScenarios,
    ironCondor,
    payoffPerShare,
    protectivePut,
    RECORDED_EXAMPLE_HOLDING,
} from '@/lib/options/strategies';

/**
 * Valores conocidos calculados a mano (acción a 100, por acción, al
 * vencimiento, sin comisiones): si el payoff se mueve, estos números lo
 * delatan.
 */
describe('payoff de estrategias contra valores conocidos', () => {
    it('covered call: cobra 3, techo en el strike 110, suelo solo la prima', () => {
        const strategy = coveredCall({ shareCost: 100, strike: 110, premium: 3 });
        expect(payoffPerShare(strategy, 90)).toBeCloseTo(-7);
        expect(payoffPerShare(strategy, 110)).toBeCloseTo(13);
        expect(payoffPerShare(strategy, 130)).toBeCloseTo(13);
        const analysis = analyzeStrategy(strategy);
        expect(analysis.maxGainPerShare).toBeCloseTo(13);
        // Si la acción vale 0: pierdes los 100 menos los 3 cobrados.
        expect(analysis.maxLossPerShare).toBeCloseTo(97);
        expect(analysis.breakevens).toHaveLength(1);
        expect(analysis.breakevens[0]).toBeCloseTo(97);
        expect(analysis.netDebitPerShare).toBeCloseTo(-3);
    });

    it('put protectora: suelo en -12 (franquicia 10 + prima 2), subida intacta', () => {
        const strategy = protectivePut({ shareCost: 100, strike: 90, premium: 2 });
        expect(payoffPerShare(strategy, 70)).toBeCloseTo(-12);
        expect(payoffPerShare(strategy, 0)).toBeCloseTo(-12);
        expect(payoffPerShare(strategy, 120)).toBeCloseTo(18);
        const analysis = analyzeStrategy(strategy);
        expect(analysis.maxLossPerShare).toBeCloseTo(12);
        expect(analysis.maxGainPerShare).toBe('unlimited');
        expect(analysis.breakevens[0]).toBeCloseTo(102);
    });

    it('collar: suelo y techo a la vez, coste neto 0,50', () => {
        const strategy = collar({ shareCost: 100, putStrike: 90, putPremium: 2, callStrike: 115, callPremium: 1.5 });
        expect(payoffPerShare(strategy, 70)).toBeCloseTo(-10.5);
        expect(payoffPerShare(strategy, 100)).toBeCloseTo(-0.5);
        expect(payoffPerShare(strategy, 130)).toBeCloseTo(14.5);
        const analysis = analyzeStrategy(strategy);
        expect(analysis.maxLossPerShare).toBeCloseTo(10.5);
        expect(analysis.maxGainPerShare).toBeCloseTo(14.5);
        expect(analysis.breakevens[0]).toBeCloseTo(100.5);
        expect(analysis.netDebitPerShare).toBeCloseTo(0.5);
    });

    it('bull call spread 100/110: pagas 4, ganas como mucho 6', () => {
        const strategy = bullCallSpread({ longStrike: 100, longPremium: 6, shortStrike: 110, shortPremium: 2 });
        expect(payoffPerShare(strategy, 90)).toBeCloseTo(-4);
        expect(payoffPerShare(strategy, 105)).toBeCloseTo(1);
        expect(payoffPerShare(strategy, 120)).toBeCloseTo(6);
        const analysis = analyzeStrategy(strategy);
        expect(analysis.maxLossPerShare).toBeCloseTo(4);
        expect(analysis.maxGainPerShare).toBeCloseTo(6);
        expect(analysis.breakevens[0]).toBeCloseTo(104);
    });

    it('bear put spread 100/90: pagas 3,50, ganas como mucho 6,50', () => {
        const strategy = bearPutSpread({ longStrike: 100, longPremium: 5, shortStrike: 90, shortPremium: 1.5 });
        expect(payoffPerShare(strategy, 110)).toBeCloseTo(-3.5);
        expect(payoffPerShare(strategy, 95)).toBeCloseTo(1.5);
        expect(payoffPerShare(strategy, 80)).toBeCloseTo(6.5);
        const analysis = analyzeStrategy(strategy);
        expect(analysis.maxLossPerShare).toBeCloseTo(3.5);
        expect(analysis.maxGainPerShare).toBeCloseTo(6.5);
        expect(analysis.breakevens[0]).toBeCloseTo(96.5);
    });

    it('iron condor 85/90/110/115: cobras 2, arriesgas 3, equilibrios 88 y 112', () => {
        const strategy = ironCondor({
            longPutStrike: 85,
            longPutPremium: 0.5,
            shortPutStrike: 90,
            shortPutPremium: 1.5,
            shortCallStrike: 110,
            shortCallPremium: 1.5,
            longCallStrike: 115,
            longCallPremium: 0.5,
        });
        expect(payoffPerShare(strategy, 100)).toBeCloseTo(2);
        expect(payoffPerShare(strategy, 87.5)).toBeCloseTo(-0.5);
        expect(payoffPerShare(strategy, 80)).toBeCloseTo(-3);
        expect(payoffPerShare(strategy, 120)).toBeCloseTo(-3);
        const analysis = analyzeStrategy(strategy);
        expect(analysis.maxGainPerShare).toBeCloseTo(2);
        expect(analysis.maxLossPerShare).toBeCloseTo(3);
        expect(analysis.breakevens).toHaveLength(2);
        expect(analysis.breakevens[0]).toBeCloseTo(88);
        expect(analysis.breakevens[1]).toBeCloseTo(112);
        expect(analysis.netDebitPerShare).toBeCloseTo(-2);
    });

    it('rechaza ejemplos que no cuadran en vez de dibujarlos', () => {
        expect(() => collar({ shareCost: 100, putStrike: 115, putPremium: 2, callStrike: 90, callPremium: 1 })).toThrow(RangeError);
        expect(() => bullCallSpread({ longStrike: 100, longPremium: 2, shortStrike: 110, shortPremium: 6 })).toThrow(RangeError);
        expect(() =>
            ironCondor({
                longPutStrike: 85,
                longPutPremium: 3,
                shortPutStrike: 90,
                shortPutPremium: 1,
                shortCallStrike: 110,
                shortCallPremium: 1,
                longCallStrike: 115,
                longCallPremium: 3,
            }),
        ).toThrow(RangeError);
        expect(() => payoffPerShare(coveredCall({ shareCost: 100, strike: 110, premium: 3 }), -1)).toThrow(RangeError);
    });
});

describe('escenarios sobre una posición (ejemplo grabado: 250 acciones, coste 80, precio 100)', () => {
    const scenarios = holdingOptionScenarios(RECORDED_EXAMPLE_HOLDING);

    it('dos contratos cubren 200 acciones y 50 quedan fuera, a la vista', () => {
        expect(scenarios.contracts).toBe(2);
        expect(scenarios.coveredShares).toBe(200);
        expect(scenarios.uncoveredShares).toBe(50);
        expect(scenarios.put).toEqual({ strike: 90, premiumPerShare: 2, totalPremium: 400 });
        expect(scenarios.call).toEqual({ strike: 110, premiumPerShare: 1.5, totalPremium: 300 });
    });

    it('caída del 30 %: la put convierte -2.500 en +1.100; la call solo amortigua 300', () => {
        const row = scenarios.rows.find((item) => item.movePercent === -30);
        expect(row?.expiryPrice).toBeCloseTo(70);
        expect(row?.stockOnlyPnl).toBeCloseTo(-2500);
        expect(row?.withPutPnl).toBeCloseTo(1100);
        expect(row?.withCallPnl).toBeCloseTo(-2200);
    });

    it('subida del 30 %: la put cuesta 400; la call recorta la ganancia a 8.800', () => {
        const row = scenarios.rows.find((item) => item.movePercent === 30);
        expect(row?.stockOnlyPnl).toBeCloseTo(12500);
        expect(row?.withPutPnl).toBeCloseTo(12100);
        expect(row?.withCallPnl).toBeCloseTo(8800);
    });

    it('suelo con put y techo con call cuadran con la tabla', () => {
        // Acción a 0: -20.000 de la posición + 200 × (90 - 2) de la put.
        expect(scenarios.putFloorPnl).toBeCloseTo(-2400);
        // En el strike 110 o por encima: 7.500 de la posición + 300 cobrados.
        expect(scenarios.callCapPnl).toBeCloseTo(7800);
    });

    it('con menos de 100 acciones no hay contrato entero que cubra la posición', () => {
        const small = holdingOptionScenarios({ quantity: 40, avgPrice: 80, currentPrice: 100 });
        expect(small.contracts).toBe(0);
        expect(small.coveredShares).toBe(0);
        expect(small.uncoveredShares).toBe(40);
        expect(small.put.totalPremium).toBe(0);
    });
});
