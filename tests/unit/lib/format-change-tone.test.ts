// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { changeDirection, changeToneClass, formatPrice, formatPriceChange } from '@/lib/format';

describe('changeToneClass', () => {
    it('lo que se verá como «0,00 %» es neutro, nunca verde ni rojo', () => {
        expect(changeToneClass(0)).toBe('text-gray-500');
        expect(changeToneClass(0.004)).toBe('text-gray-500');
        expect(changeToneClass(-0.004)).toBe('text-gray-500');
        expect(changeToneClass(0.0049)).toBe('text-gray-500');
        expect(changeToneClass(-0.0049)).toBe('text-gray-500');
    });

    it('a partir de 0,005 ya se ve «0,01 %» y lleva tono', () => {
        expect(changeToneClass(0.005)).toBe('text-good');
        expect(changeToneClass(-0.005)).toBe('text-bad');
        expect(changeToneClass(5.5)).toBe('text-good');
        expect(changeToneClass(-4.2)).toBe('text-bad');
    });

    it('sin dato o cifra rota: neutro, nunca un tono inventado', () => {
        expect(changeToneClass(null)).toBe('text-gray-500');
        expect(changeToneClass(NaN)).toBe('text-gray-500');
        expect(changeToneClass(Infinity)).toBe('text-gray-500');
        expect(changeToneClass(-Infinity)).toBe('text-gray-500');
    });
});

describe('changeDirection', () => {
    it('misma frontera redondeada: neutro bajo 0,005; arriba/abajo desde 0,005', () => {
        expect(changeDirection(0)).toBe('neutral');
        expect(changeDirection(0.0049)).toBe('neutral');
        expect(changeDirection(-0.0049)).toBe('neutral');
        expect(changeDirection(0.005)).toBe('up');
        expect(changeDirection(-0.005)).toBe('down');
    });

    it('sin dato o cifra rota: neutro', () => {
        expect(changeDirection(null)).toBe('neutral');
        expect(changeDirection(NaN)).toBe('neutral');
        expect(changeDirection(Infinity)).toBe('neutral');
        expect(changeDirection(-Infinity)).toBe('neutral');
    });
});

describe('cordura de decimales en premercado', () => {
    it('una resta diminuta no sale con 10 decimales ni signo', () => {
        expect(formatPrice(-0.0000003052, 'USD')).toBe('0,00 US$');
        expect(formatPriceChange(-0.0000003052, 'USD')).toBe('0,00 US$');
        expect(formatPriceChange(-0.004, 'USD')).toBe('0,00 US$');
    });
    it('microcap real y penny conservan decimales útiles, máximo 4', () => {
        expect(formatPrice(0.0011, 'USD')).toContain('0,0011');
        expect(formatPriceChange(0.123456, 'USD')).toBe('+0,1235 US$');
        expect(formatPriceChange(-1.5, 'EUR')).toBe('−1,50 €');
        expect(formatPriceChange(1.5, null)).toBe('+1,50');
        expect(formatPriceChange(null, 'USD')).toBeNull();
    });
});
