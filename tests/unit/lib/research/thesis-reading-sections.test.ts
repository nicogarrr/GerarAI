import { describe, expect, it } from 'vitest';

import { demoteEvidenceGaps, isEvidenceGapParagraph, readingSections } from '@/lib/research/thesis-reading-sections';

const OLD_MEMO = `# Tesis ACME

## 1. Resumen ejecutivo

Texto del resumen.

## Catalizadores

- Resultados del 3T (12 nov)
- **Investor day** en enero

## Riesgos

La deuda vence en 2027
y el refinanciado es caro.

| Métrica | Valor |
|---|---|
| ND/EBITDA | 3,1 |
`;

describe('readingSections (A10: tesis antigua solo con markdown)', () => {
    it('con narrative_sections las usa tal cual', () => {
        const sections = [{ titulo: 'Negocio', parrafos: ['Uno.'] }];
        expect(readingSections({ narrative_sections: sections, thesis_markdown: OLD_MEMO })).toBe(sections);
    });

    it('sin secciones, deriva catalizadores y riesgos del memo markdown', () => {
        const sections = readingSections({ narrative_sections: [], thesis_markdown: OLD_MEMO, executive_summary: 'Resumen.' });
        expect(sections.map((s) => s.titulo)).toEqual(['Catalizadores', 'Riesgos']);
        expect(sections[0].parrafos).toEqual(['Resultados del 3T (12 nov)', 'Investor day en enero']);
        // Prosa en varias líneas = un párrafo; la tabla no se convierte en prosa ilegible.
        expect(sections[1].parrafos).toEqual(['La deuda vence en 2027 y el refinanciado es caro.']);
    });

    it('sin resumen aparte, la sección de resumen del memo se conserva', () => {
        const sections = readingSections({ narrative_sections: null, thesis_markdown: OLD_MEMO });
        expect(sections[0]).toEqual({ titulo: 'Resumen ejecutivo', parrafos: ['Texto del resumen.'] });
    });

    it('sin secciones ni markdown no inventa nada', () => {
        expect(readingSections({ narrative_sections: [], thesis_markdown: '  ' })).toEqual([]);
        expect(readingSections({})).toEqual([]);
    });
    it('no convierte código de un memo antiguo en una sección editorial', () => {
        const markdown = ['## Resumen ejecutivo', 'Texto primero', '', '```text', '## Falso', 'Contenido literal', '```', '', '## Riesgos', 'Texto segundo'].join('\n');
        expect(readingSections({ thesis_markdown: markdown })).toEqual([
            { titulo: 'Resumen ejecutivo', parrafos: ['Texto primero'] },
            { titulo: 'Riesgos', parrafos: ['Texto segundo'] },
        ]);
    });

});

describe('demoteEvidenceGaps (huecos «sin evidencia» en el núcleo)', () => {
    it('degrada el párrafo-hueco y la sección que queda vacía, contando el hueco', () => {
        const { sections, gapCount } = demoteEvidenceGaps([
            { titulo: 'Negocio', parrafos: ['Vende suscripciones a hospitales.', 'Sin evidencia de contratos plurianuales.'] },
            { titulo: 'Foso', parrafos: ['No hay evidencia disponible sobre costes de cambio.'] },
        ]);
        expect(gapCount).toBe(2);
        expect(sections).toEqual([{ titulo: 'Negocio', parrafos: ['Vende suscripciones a hospitales.'] }]);
    });

    it('conserva el análisis sustantivo largo que menciona un límite y el que cita fuente', () => {
        const largo = 'La compañía retiene al 94 % de sus clientes y sube precios cada año sin perder volumen, '
            + 'aunque sin evidencia de que pueda repetirlo en el segmento nuevo, donde dos rivales ya '
            + 'descuentan un 20 % y el coste de captación se ha duplicado en tres trimestres seguidos.';
        expect(isEvidenceGapParagraph(largo)).toBe(false);
        expect(isEvidenceGapParagraph('Sin evidencia en el 10-K. Fuente: https://www.sec.gov/Archives/x.htm')).toBe(false);
        expect(isEvidenceGapParagraph('Insufficient evidence on churn.')).toBe(true);
    });

    it.each([
        'Retiene al 94 % de sus clientes, aunque sin datos verificables sobre el nuevo segmento.',
        'Sin evidencia sobre la expansión internacional. Los ingresos locales subieron un 18 %.',
        'Insufficient evidence on churn, but gross margins improved from 41% to 45%.',
        'No hay datos disponibles del segmento nuevo; la deuda neta cayó en el último trimestre.',
        'Sin evidencia sobre la expansión internacional, los ingresos locales subieron un 18 %.',
        'No data available for enterprise churn, gross margins improved from 41% to 45%.',
    ])('mantiene íntegro un párrafo con una afirmación y una salvedad: %s', (parrafo) => {
        expect(demoteEvidenceGaps([{ titulo: 'Evidencia', parrafos: [parrafo] }])).toEqual({
            sections: [{ titulo: 'Evidencia', parrafos: [parrafo] }], gapCount: 0,
        });
    });

});
