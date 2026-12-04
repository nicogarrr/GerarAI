import { describe, expect, it } from 'vitest';
import { CSV_BOM, toCsv } from '@/lib/export/csv';

describe('toCsv', () => {
    it('cabecera + filas con CRLF y salto final', () => {
        expect(toCsv(['a', 'b'], [[1, 'x'], [2, 'y']])).toBe('a,b\r\n1,x\r\n2,y\r\n');
    });

    it('sin filas deja solo la cabecera', () => {
        expect(toCsv(['a'], [])).toBe('a\r\n');
    });

    it('ausentes (null, undefined, NaN, Infinity) son celdas vacías, nunca 0 ni N/D', () => {
        expect(toCsv(['a', 'b', 'c', 'd', 'e'], [[null, undefined, Number.NaN, Infinity, -Infinity]])).toBe(
            'a,b,c,d,e\r\n,,,,\r\n',
        );
    });

    it('el cero real se conserva', () => {
        expect(toCsv(['a'], [[0]])).toBe('a\r\n0\r\n');
    });

    it('comillas, delimitador y saltos de línea se entrecomillan y las comillas se duplican', () => {
        expect(toCsv(['n'], [['Acme, "Inc"'], ['a\nb'], ['a\rb']])).toBe('n\r\n"Acme, ""Inc"""\r\n"a\nb"\r\n"a\rb"\r\n');
    });

    it('con delimitador ; la coma no obliga a entrecomillar, pero el ; sí', () => {
        expect(toCsv(['n'], [['a,b'], ['a;b']], { delimiter: ';' })).toBe('n\r\na,b\r\n"a;b"\r\n');
    });

    it('decimal coma solo cambia el separador de números, no el de textos', () => {
        expect(toCsv(['n', 't'], [[1.5, '1.5']], { delimiter: ';', decimal: ',' })).toBe('n;t\r\n1,5;1.5\r\n');
    });

    it('números crudos: sin separador de miles, negativos sin apóstrofo', () => {
        expect(toCsv(['n'], [[2500000000000], [-1.5]])).toBe('n\r\n2500000000000\r\n-1.5\r\n');
    });

    it('textos que empiezan por = + - @ tab CR llevan apóstrofo (inyección de fórmulas)', () => {
        const rows = [['=1+1'], ['+SUM(A1)'], ['-2+3'], ['@cmd'], ['\tx'], ['\rx']];
        const out = toCsv(['n'], rows).split('\r\n');
        expect(out.slice(1, 5)).toEqual(["'=1+1", "'+SUM(A1)", "'-2+3", "'@cmd"]);
        expect(out[5]).toBe("'\tx");
        expect(out.join('\r\n')).toContain('"\'\rx"');
    });

    it('un texto normal no se toca; el apóstrofo no se añade en medio', () => {
        expect(toCsv(['n'], [['a=b'], ['Apple']])).toBe('n\r\na=b\r\nApple\r\n');
    });

    it('la cabecera también se escapa', () => {
        expect(toCsv(['a,b'], [])).toBe('"a,b"\r\n');
    });

    it('CSV_BOM es U+FEFF', () => {
        expect(CSV_BOM).toBe('\ufeff');
    });
});
