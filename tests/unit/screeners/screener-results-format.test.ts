import { describe, expect, it } from 'vitest';

import { formatScreenCriterionRight, formatScreenCriterionValue, formatScreenOperator, formatScreenRank } from '@/lib/screener-results';

describe('formato de resultados del screener', () => {
    it('escribe los ratios como porcentajes es-ES, no como decimales crudos', () => {
        expect(formatScreenCriterionValue('0.8573', 'roic')).toMatch(/^85,73\s%$/);
        expect(formatScreenCriterionRight('0.1', 'roic')).toMatch(/^10,00\s%$/);
        expect(formatScreenCriterionValue('0.15', 'net_margin')).toMatch(/^15,00\s%$/);
    });

    it('acota el margen de seguridad fuera de banda en criterio y ranking', () => {
        // AMD/CRWV -776 % y PRM +96 % (27x) no se publican como cifra exacta.
        expect(formatScreenCriterionValue('-7.766', 'margen_seguridad')).toMatch(/^≤ -100,00\s%$/);
        expect(formatScreenCriterionValue('0.96', 'margen_seguridad')).toMatch(/^≥ 80,00\s%$/);
        expect(formatScreenCriterionValue('0.5', 'margen_seguridad')).toMatch(/^50,00\s%$/);
        expect(formatScreenRank('-7.766', 'margen_seguridad')).toMatch(/^≤ -100,00\s%$/);
        expect(formatScreenRank('0.25', 'net_margin')).toMatch(/^25,00\s%$/);
        expect(formatScreenRank('3.951', 'net_margin')).toMatch(/^≥ 100,00\s%$/);
    });

    it('añade el múltiplo y no inventa divisa en importes', () => {
        expect(formatScreenCriterionValue('2.5', 'net_debt_to_ebitda')).toBe('2,5×');
        expect(formatScreenCriterionValue('5140000000000', 'market_cap')).toBe('5,14 billones');
    });

    it('importe monetario con la divisa real del hecho, no USD (A19)', () => {
        expect(formatScreenCriterionValue('5000000000', 'revenue', 'es', 'EUR')).toContain('€');
        expect(formatScreenCriterionValue('5000000000', 'revenue', 'es', 'USD')).toContain('US$');
        expect(formatScreenCriterionValue('5000000000', 'revenue')).not.toContain('$');
        // Peniques no son libras: GBp no debe salir rotulado como GBP.
        expect(formatScreenCriterionValue('5000000000', 'revenue', 'es', 'GBp')).not.toContain('GBP');
    });

    it('usa los símbolos matemáticos en lugar de ASCII', () => {
        expect(formatScreenOperator('>=')).toBe('≥');
        expect(formatScreenOperator('<=')).toBe('≤');
        expect(formatScreenOperator('!=')).toBe('≠');
        expect(formatScreenOperator('==')).toBe('=');
        expect(formatScreenOperator('>')).toBe('>');
    });
});
