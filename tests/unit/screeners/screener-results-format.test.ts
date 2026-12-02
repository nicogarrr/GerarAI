import { describe, expect, it } from 'vitest';

import { formatScreenCriterionRight, formatScreenCriterionValue, formatScreenOperator } from '@/lib/screener-results';

describe('formato de resultados del screener', () => {
    it('escribe los ratios como porcentajes es-ES, no como decimales crudos', () => {
        expect(formatScreenCriterionValue('0.8573', 'roic')).toMatch(/^85,73\s%$/);
        expect(formatScreenCriterionRight('0.1', 'roic')).toMatch(/^10,00\s%$/);
        expect(formatScreenCriterionValue('0.15', 'net_margin')).toMatch(/^15,00\s%$/);
    });

    it('añade el múltiplo y no inventa divisa en importes', () => {
        expect(formatScreenCriterionValue('2.5', 'net_debt_to_ebitda')).toBe('2,5×');
        expect(formatScreenCriterionValue('5140000000000', 'market_cap')).toBe('5,14 billones');
    });

    it('usa los símbolos matemáticos en lugar de ASCII', () => {
        expect(formatScreenOperator('>=')).toBe('≥');
        expect(formatScreenOperator('<=')).toBe('≤');
        expect(formatScreenOperator('!=')).toBe('≠');
        expect(formatScreenOperator('==')).toBe('=');
        expect(formatScreenOperator('>')).toBe('>');
    });
});
