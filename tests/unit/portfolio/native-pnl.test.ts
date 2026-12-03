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

    it('cero en cualquiera de las dos no es contradicción', () => {
        expect(nativePnlIfContradicts({ ...base, gain: 0 })).toBeNull();
        expect(nativePnlIfContradicts({ ...base, nativeGain: 0 })).toBeNull();
    });

    it('sin coste nativo fiable: importe sí, porcentaje no (nunca inventado)', () => {
        expect(nativePnlIfContradicts({ ...base, nativeCost: null })).toEqual({ amount: -10, percent: null, currency: 'USD' });
        expect(nativePnlIfContradicts({ ...base, nativeCost: 0 })).toEqual({ amount: -10, percent: null, currency: 'USD' });
        expect(nativePnlIfContradicts({ ...base, nativeCost: -30 })).toEqual({ amount: -10, percent: null, currency: 'USD' });
    });
});
