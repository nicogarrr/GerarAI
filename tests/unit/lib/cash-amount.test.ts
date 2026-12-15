import { describe, expect, it } from 'vitest';

import { isCashInRange, isStorableCash, isValidCashDate } from '@/lib/portfolio/cash-amount';

describe('cash-amount', () => {
    it.each(['1234567890.12', '99999999.99', '123456789012.34', '999999999999.99', '9999999999999999.99', '-500.5', '0.01', '10'])(
        'acepta %s (2 decimales como máximo, en rango)',
        (text) => expect(isStorableCash(Number(text))).toBe(true),
    );

    it.each(['10.123', '1234567890.123', '0.001', '100000000000000000', '-100000000000000000'])(
        'rechaza %s',
        (text) => expect(isStorableCash(Number(text))).toBe(false),
    );

    it('no rechaza ningún saldo de 2 decimales en rango (barrido determinista contra referencia exacta)', () => {
        let seed = 12345;
        const next = () => (seed = (seed * 1103515245 + 12345) % 2147483648);
        let rejected = 0;
        for (let i = 0; i < 40000; i++) {
            // Céntimos enteros (referencia exacta) de 1 a 15 dígitos, texto construido sin floats.
            const digits = 3 + (next() % 13);
            let cents = String(1 + (next() % 9));
            for (let d = 1; d < digits; d++) cents += String(next() % 10);
            const text = `${cents.slice(0, -2)}.${cents.slice(-2)}`;
            if (!isStorableCash(Number(text))) rejected++;
        }
        expect(rejected).toBe(0);
    });

    it('el total al sumar solo se juzga por rango', () => {
        expect(isCashInRange(0.1 + 0.2)).toBe(true);
        expect(isCashInRange(9000000000000000 + 2000000000000000)).toBe(false);
    });
});

describe('isValidCashDate: fecha del saldo no futura (backend 422)', () => {
    it('hoy y pasado valen; mañana, fechas imposibles y formatos raros no', () => {
        expect(isValidCashDate('2026-12-15', '2026-12-15')).toBe(true);
        expect(isValidCashDate('2026-11-30', '2026-12-15')).toBe(true);
        expect(isValidCashDate('2026-12-16', '2026-12-15')).toBe(false);
        expect(isValidCashDate('2026-02-30', '2026-12-15')).toBe(false);
        expect(isValidCashDate('', '2026-12-15')).toBe(false);
        expect(isValidCashDate('15/12/2026', '2026-12-15')).toBe(false);
    });
});
