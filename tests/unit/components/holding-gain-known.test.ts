import { describe, expect, it } from 'vitest';
import { holdingGainKnown } from '@/components/portfolio/PortfolioHoldings';

// Antes: scripts/portfolio-unknown-return-guard.test.ts, que fijaba con regex
// las condiciones dentro del helper y el número de llamadas en el fuente
// (estaba en rojo tras extraer el precio medio a otro helper, sin que la
// regla cambiara). La regla se comprueba ejecutándola: sin coste, sin
// cotización o sin conversión no hay rentabilidad que mostrar (N/D, nunca un
// 0 inventado). El pintado móvil/escritorio lo cubre
// PortfolioHoldings.sort.test.tsx.
const holding = (over: Record<string, unknown> = {}) => ({
    cost: 1000, gain: 200, gainPercent: 20, fxMissing: false, quoteMissing: false, pnlBasis: null,
    ...over,
}) as Parameters<typeof holdingGainKnown>[0];

describe('holdingGainKnown', () => {
    it('con coste, cotización y conversión la G/P es mostrable', () => {
        expect(holdingGainKnown(holding())).toBe(true);
        expect(holdingGainKnown(holding({ gain: -50, gainPercent: -5 }))).toBe(true);
        expect(holdingGainKnown(holding({ gain: 0, gainPercent: 0 }))).toBe(true);
    });

    it.each([
        ['sin conversión FX', { fxMissing: true }],
        ['sin cotización', { quoteMissing: true }],
        ['coste cero', { cost: 0 }],
        ['coste negativo', { cost: -1 }],
        ['coste ausente', { cost: null }],
        ['ganancia ausente', { gain: null }],
        ['porcentaje ausente', { gainPercent: null }],
        ['porcentaje no finito', { gainPercent: Number.NaN }],
    ])('%s: G/P desconocida', (_caso, over) => {
        expect(holdingGainKnown(holding(over))).toBe(false);
    });

    it('sin cotización pero con venta ejecutada, la G/P estimada sí se muestra', () => {
        expect(holdingGainKnown(holding({ quoteMissing: true, pnlBasis: 'last_sell' }))).toBe(true);
        expect(holdingGainKnown(holding({ quoteMissing: true, pnlBasis: 'last_sell', fxMissing: true }))).toBe(false);
    });
});
