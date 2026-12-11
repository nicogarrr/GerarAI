import { describe, expect, it } from 'vitest';
import { formatAlertThreshold } from '@/lib/format';

describe('formatAlertThreshold', () => {
    it('marks only rounded labels as approximate and uses the visible locale', () => {
        expect(formatAlertThreshold('3.19591436')).toBe('≈3,1959');
        expect(formatAlertThreshold(3.19591436, 'en')).toBe('≈3.1959');
        expect(formatAlertThreshold(150.123456)).toBe('≈150,12');
        expect(formatAlertThreshold(25.123456)).toBe('≈25,123');
        expect(formatAlertThreshold(3.1959)).toBe('3,1959');
        expect(formatAlertThreshold('210')).toBe('210');
    });

    it.each([
        ['3.1959000000000000001', '≈3,1959', '≈3.1959'],
        ['99.9999999999999999', '≈100', '≈100'],
        ['9007199254740993', '9.007.199.254.740.993', '9,007,199,254,740,993'],
        ['-0.0001500000000000001', '≈-0,0002', '≈-0.0002'],
        ['+31959000000000000001e-19', '≈3,1959', '≈3.1959'],
        ['1.23456789e-7', '1,23456789E-7', '1.23456789E-7'],
    ])('keeps the exact stored decimal until the display decision (%s)', (input, es, en) => {
        expect(formatAlertThreshold(input, 'es')).toBe(es);
        expect(formatAlertThreshold(input, 'en')).toBe(en);
    });

    it('does not relabel a small nonzero threshold as zero', () => {
        expect(formatAlertThreshold('1e-7', 'en')).toBe('1E-7');
        expect(formatAlertThreshold('1e-500')).toBeNull();
        expect(formatAlertThreshold(0)).toBe('0');
    });

    it('only accepts stored decimal grammar and does not reinterpret localized text', () => {
        expect(formatAlertThreshold('1.234')).toBe('1,234');
        for (const value of ['1,234', 'abc', true, 'Infinity', ' ', null]) {
            expect(formatAlertThreshold(value)).toBeNull();
        }
    });
});
