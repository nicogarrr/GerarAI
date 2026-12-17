import { describe, expect, it } from 'vitest';
import { createFormatters } from '@/lib/format';
import { formatWipeoutShock } from '@/lib/portfolio/wipeout-display';

const limits = [
    [Number.MIN_VALUE, 0, '< 0,01 %', '< 0.01%'],
    [0.00009999, 0, '< 0,01 %', '< 0.01%'],
    [0.0001, 0, '0,01 %', '0.01%'],
    [0.0049, 0, '0,49 %', '0.49%'],
    [0.005, 0, '1 %', '1%'],
    [0.2, 0, '20 %', '20%'],
    [-Number.MIN_VALUE, 1, '> -0,01 %', '> -0.01%'],
    [-0.00009999, 1, '> -0,01 %', '> -0.01%'],
    [-0.0001, 1, '-0,01 %', '-0.01%'],
    [-0.00049, 1, '-0,05 %', '-0.05%'],
    [-0.0005, 1, '-0,1 %', '-0.1%'],
    [-0.2, 1, '-20,0 %', '-20.0%'],
    [0, 0, '0 %', '0%'],
    [-0, 1, '0,0 %', '0.0%'],
] as const;

describe('presentación del umbral de anulación', () => {
    it.each(limits)('conserva magnitud no nula y signo: ratio %s, precisión %s', (ratio, digits, es, en) => {
        const expected = (text: string) => {
            const bound = text.slice(2).replaceAll(' ', '\u00a0');
            const zero = text.endsWith(' %') ? '0\u00a0%' : '0%';
            return text.startsWith('< ')
                ? { kind: 'interval', lower: zero, upper: bound }
                : text.startsWith('> ')
                  ? { kind: 'interval', lower: bound, upper: zero }
                  : { kind: 'value', value: text };
        };
        expect(formatWipeoutShock(createFormatters('es'), ratio, digits)).toEqual(expected(es));
        expect(formatWipeoutShock(createFormatters('en'), ratio, digits)).toEqual(expected(en));
    });
});
