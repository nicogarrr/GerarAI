import { describe, expect, it } from 'vitest';

import { buildTablePdf, buildXlsx } from '@/lib/export/table-export';

describe('buildXlsx', () => {
    it('genera un ZIP con la hoja y escapa fórmulas y XML', () => {
        const bytes = buildXlsx(
            ['Empresa', '=formula', 'Valor'],
            [['A&B <x>', ' =1+1', 12.5], ['Sin dato', null, -3]],
        );
        const text = new TextDecoder().decode(bytes);
        expect(bytes[0]).toBe(0x50); // P
        expect(bytes[1]).toBe(0x4b); // K
        expect(text).toContain('xl/worksheets/sheet1.xml');
        expect(text).toContain('A&amp;B &lt;x&gt;');
        expect(text).toContain("'=formula");
        expect(text).toContain("' =1+1");
        expect(text).toContain('<v>12.5</v>');
        expect(text).toContain('<v>-3</v>');
    });
});

describe('buildTablePdf', () => {
    it('genera un PDF con título y filas, escapando paréntesis', () => {
        const bytes = buildTablePdf('Cartera', ['Ticker', 'Valor'], [['ASTS (x)', 100]]);
        const text = new TextDecoder('latin1').decode(bytes);
        expect(text.startsWith('%PDF-')).toBe(true);
        expect(text).toContain('(Cartera)');
        expect(text).toContain('ASTS \\(x\\) | 100');
        expect(text).toContain('%%EOF');
    });

    it('pagina tablas largas sin perder filas', () => {
        const rows = Array.from({ length: 100 }, (_, i) => [`Fila ${i}`]);
        const text = new TextDecoder('latin1').decode(buildTablePdf('T', ['A'], rows));
        expect(text).toContain('/Count 3');
        expect(text).toContain('Fila 99');
    });
});
