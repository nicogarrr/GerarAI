// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { changeToneClass } from '@/lib/format';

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
