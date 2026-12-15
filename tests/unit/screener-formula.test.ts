import { describe, expect, it } from 'vitest';

import {
    appendMetricToFormula,
    checkFormula,
    evaluateFormula,
    FORMULA_TEMPLATES,
} from '@/lib/screener-formula';

describe('checkFormula (espejo del SafeFormula del backend)', () => {
    it('acepta la gramática segura y lista las métricas que usa', () => {
        expect(checkFormula('roic - roa')).toEqual({ ok: true, names: ['roa', 'roic'] });
        expect(checkFormula('max(roic, roe) - wacc').ok).toBe(true);
        expect(checkFormula('abs(net_debt) / ebitda').ok).toBe(true);
        expect(checkFormula('-(free_cash_flow / revenue) * 100').ok).toBe(true);
        expect(checkFormula(' roic ').ok).toBe(true);
    });

    it('rechaza lo que el backend rechaza, con el motivo', () => {
        expect(checkFormula('')).toMatchObject({ ok: false, code: 'empty' });
        expect(checkFormula('roic -')).toMatchObject({ ok: false, code: 'syntax' });
        expect(checkFormula('(roic')).toMatchObject({ ok: false, code: 'syntax' });
        expect(checkFormula('roic > roa')).toMatchObject({ ok: false, code: 'syntax' });
        expect(checkFormula('roic; import os')).toMatchObject({ ok: false, code: 'syntax' });
        expect(checkFormula('sqrt(roic)')).toMatchObject({ ok: false, code: 'badFunction', detail: 'sqrt' });
        expect(checkFormula('__import__(1)')).toMatchObject({ ok: false, code: 'badFunction' });
        expect(checkFormula('abs(roic, roa)')).toMatchObject({ ok: false, code: 'arity', detail: 'abs' });
        expect(checkFormula('min(roic)')).toMatchObject({ ok: false, code: 'arity', detail: 'min' });
        expect(checkFormula('ROIC')).toMatchObject({ ok: false, code: 'badName', detail: 'ROIC' });
        expect(checkFormula('x')).toMatchObject({ ok: false, code: 'badName' });
        expect(checkFormula('1e999')).toMatchObject({ ok: false, code: 'outOfRange' });
        expect(checkFormula('1e-400')).toMatchObject({ ok: false, code: 'outOfRange' });
        expect(checkFormula('a'.repeat(1001))).toMatchObject({ ok: false, code: 'tooLong' });
        expect(checkFormula('-'.repeat(100) + '1')).toMatchObject({ ok: false, code: 'tooNested' });
        expect(checkFormula('('.repeat(100) + '1' + ')'.repeat(100))).toMatchObject({ ok: false, code: 'tooNested' });
    });

    it('todas las plantillas son fórmulas válidas', () => {
        for (const template of FORMULA_TEMPLATES) {
            expect(checkFormula(template.formula).ok, template.id).toBe(true);
        }
    });
});

describe('evaluateFormula', () => {
    it('evalúa con la precedencia de Python', () => {
        expect(evaluateFormula('-2**2', {})).toBe(-4);
        expect(evaluateFormula('2**3**2', {})).toBe(512);
        expect(evaluateFormula('2**-2', {})).toBe(0.25);
        expect(evaluateFormula('roic - wacc', { roic: 0.2, wacc: 0.08 })).toBeCloseTo(0.12);
        expect(evaluateFormula('max(roic, roe)', { roic: 0.2, roe: 0.15 })).toBe(0.2);
    });

    it('nunca inventa un número: falta dato, división por cero o exponente inseguro', () => {
        expect(evaluateFormula('roic - wacc', { roic: 0.2 })).toBeNull();
        expect(evaluateFormula('1 / 0', {})).toBeNull();
        expect(evaluateFormula('2**11', {})).toBeNull();
        expect(evaluateFormula('sqrt(roic)', { roic: 4 })).toBeNull();
    });
});

describe('appendMetricToFormula', () => {
    it('inserta la métrica sin dejar la fórmula a medias', () => {
        expect(appendMetricToFormula('', 'roic')).toBe('roic');
        expect(appendMetricToFormula('roic', 'roa')).toBe('roic - roa');
        expect(appendMetricToFormula('roic -', 'roa')).toBe('roic - roa');
        expect(appendMetricToFormula('max(roic,', 'roe')).toBe('max(roic, roe');
        expect(checkFormula(appendMetricToFormula('max(roic,', 'roe') + ')').ok).toBe(true);
    });
});
