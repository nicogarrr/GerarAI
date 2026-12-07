/**
 * Propiedad fast-check (#6870): Sharpe y caida maxima no se pintan con menos
 * de 30 sesiones, y a partir de 30 siempre se consideran suficientes.
 *
 * El bug: con 2 sesiones de historial se pintaban Sharpe y drawdown con
 * numeros sin sentido estadistico (p. ej. Sharpe -5,55). El fix exige
 * MIN_SESSIONS_FOR_RISK_STATS = 30 y un guard unico, hasEnoughRiskHistory.
 *
 * Propiedades:
 * 1. hasEnoughRiskHistory(n) === true si y solo si n es un numero finito
 *    >= 30. Los bordes 29/30 se muestrean SIEMPRE: con un entero uniforme
 *    acertar 30 es ~3 % por corrida y un mutante con el umbral corrido
 *    pasaria por suerte (comprobado en #6840).
 * 2. null, undefined, NaN e Infinity nunca bastan.
 * 3. El umbral publico es exactamente 30 (fija el contrato del fix, no un
 *    numero cualquiera).
 *
 * Mutante que la rompe: umbral desplazado (>= 20 o >= 31) o guard que
 * admite NaN -> cae 1 al instante.
 */
import { describe, expect, it } from 'vitest';
import fc from 'fast-check';

import { MIN_SESSIONS_FOR_RISK_STATS, hasEnoughRiskHistory } from '@/lib/portfolio/risk-history';

describe('hasEnoughRiskHistory (propiedad #6870)', () => {
    it('el umbral publico del fix es 30 sesiones', () => {
        expect(MIN_SESSIONS_FOR_RISK_STATS).toBe(30);
    });

    it('equivale exactamente a «entero finito >= 30» para cualquier entrada', () => {
        const sessions = fc.oneof(
            fc.constantFrom(0, 1, 2, 28, 29, 30, 31, 100, -1),
            fc.integer({ min: -1000, max: 1000 }),
            fc.double(),
            fc.constantFrom(null, undefined, Number.NaN, Number.POSITIVE_INFINITY, '30', 'abc'),
        );
        fc.assert(
            fc.property(sessions, (n) => {
                const expected = typeof n === 'number' && Number.isFinite(n) && n >= 30;
                expect(hasEnoughRiskHistory(n as number)).toBe(expected);
            }),
        );
    });

    it('29 sesiones nunca bastan y 30 siempre bastan', () => {
        fc.assert(
            fc.property(fc.integer({ min: 0, max: 29 }), fc.integer({ min: 30, max: 100_000 }), (few, enough) => {
                expect(hasEnoughRiskHistory(few)).toBe(false);
                expect(hasEnoughRiskHistory(enough)).toBe(true);
            }),
        );
    });
});
