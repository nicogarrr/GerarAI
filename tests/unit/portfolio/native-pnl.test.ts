import { describe, expect, it } from 'vitest';

import { nativePnlIfContradicts } from '@/lib/portfolio-native-pnl';

const base = {
    gain: 50,
    gainKnown: true,
    nativeGain: -10,
    nativeCost: 100,
    nativeCurrency: 'USD',
    baseCurrency: 'EUR',
};

describe('nativePnlIfContradicts', () => {
    it('contradicción de signo: muestra la G/P nativa con su porcentaje sobre el coste', () => {
        expect(nativePnlIfContradicts(base)).toEqual({ amount: -10, percent: -10, currency: 'USD' });
        expect(nativePnlIfContradicts({ ...base, gain: -50, nativeGain: 10 })).toEqual({ amount: 10, percent: 10, currency: 'USD' });
    });

    it('mismo signo en ambas divisas: no se muestra nada', () => {
        expect(nativePnlIfContradicts({ ...base, nativeGain: 10 })).toBeNull();
        expect(nativePnlIfContradicts({ ...base, gain: -50, nativeGain: -10 })).toBeNull();
    });

    it('sin G/P base conocida o sin G/P nativa: no se muestra nada', () => {
        expect(nativePnlIfContradicts({ ...base, gainKnown: false })).toBeNull();
        expect(nativePnlIfContradicts({ ...base, nativeGain: null })).toBeNull();
        expect(nativePnlIfContradicts({ ...base, nativeGain: Number.NaN })).toBeNull();
    });

    it('divisas iguales o ausentes: no aplica', () => {
        expect(nativePnlIfContradicts({ ...base, nativeCurrency: 'EUR' })).toBeNull();
        expect(nativePnlIfContradicts({ ...base, nativeCurrency: '' })).toBeNull();
        expect(nativePnlIfContradicts({ ...base, baseCurrency: '' })).toBeNull();
    });

    it('lo que se pinta 0,00 no contradice: la comparación usa el importe redondeado a céntimos', () => {
        // gain 0,004 se pinta «0,00 €»: sin contradicción visible, no hay aviso.
        expect(nativePnlIfContradicts({ ...base, gain: 0.004 })).toBeNull();
        expect(nativePnlIfContradicts({ ...base, gain: -0.004, nativeGain: 10 })).toBeNull();
        expect(nativePnlIfContradicts({ ...base, nativeGain: -0.004 })).toBeNull();
        // -0,005 se pinta «-0,01» (Intl aleja el medio de cero): también aplica.
        expect(nativePnlIfContradicts({ ...base, gain: -0.005, nativeGain: 10 })).toEqual({ amount: 10, percent: 10, currency: 'USD' });
        // 0,006 se redondea a 0,01: eso SÍ se ve distinto de cero y el aviso aplica.
        expect(nativePnlIfContradicts({ ...base, gain: 0.006 })).toEqual({ amount: -10, percent: -10, currency: 'USD' });
        expect(nativePnlIfContradicts({ ...base, gain: -50, nativeGain: 0.006 })).toEqual({ amount: 0.006, percent: 0.006, currency: 'USD' });
        expect(nativePnlIfContradicts({ ...base, nativeGain: -0.006 })).toEqual({ amount: -0.006, percent: -0.006, currency: 'USD' });
        // -0,005 nativa se pinta «-0,01» (el medio se aleja de cero): tambien aplica.
        expect(nativePnlIfContradicts({ ...base, nativeGain: -0.005 })).toEqual({ amount: -0.005, percent: -0.005, currency: 'USD' });
    });

    it('cero en cualquiera de las dos no es contradicción', () => {
        expect(nativePnlIfContradicts({ ...base, gain: 0 })).toBeNull();
        expect(nativePnlIfContradicts({ ...base, nativeGain: 0 })).toBeNull();
    });

    it('sin coste nativo fiable: importe sí, porcentaje no (nunca inventado)', () => {
        expect(nativePnlIfContradicts({ ...base, nativeCost: null })).toEqual({ amount: -10, percent: null, currency: 'USD' });
        expect(nativePnlIfContradicts({ ...base, nativeCost: 0 })).toEqual({ amount: -10, percent: null, currency: 'USD' });
        expect(nativePnlIfContradicts({ ...base, nativeCost: -30 })).toEqual({ amount: -10, percent: null, currency: 'USD' });
        expect(nativePnlIfContradicts({ ...base, nativeCost: Number.POSITIVE_INFINITY })).toEqual({ amount: -10, percent: null, currency: 'USD' });
    });
});
