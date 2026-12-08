import { describe, expect, it } from 'vitest';

import { CONSENSUS_WARNING_CODE, consensusWarningCurrency, extractConsensusWarning } from '@/lib/research/consensus-warning';

const warning = {
    code: CONSENSUS_WARNING_CODE,
    our_value: 238.55,
    consensus: 41.59,
    gap_pct: 4.7355,
    target_low: 29,
    target_high: 64,
};
const basis = (w: unknown) => ({ consensus_check: { warning: w } });

describe('extractConsensusWarning', () => {
    it('lee el aviso del motor con sus cifras', () => {
        expect(extractConsensusWarning(basis(warning))).toEqual({
            ourValue: 238.55,
            consensus: 41.59,
            gap: 4.7355,
            targetLow: 29,
            targetHigh: 64,
            above: true,
        });
    });

    it('valor por debajo del consenso: above=false', () => {
        expect(extractConsensusWarning(basis({ ...warning, gap_pct: -0.6 }))?.above).toBe(false);
    });

    it('acepta cifras en texto numérico', () => {
        expect(extractConsensusWarning(basis({ ...warning, our_value: '238.55', consensus: '41.59', gap_pct: '4.7355' }))?.ourValue).toBe(238.55);
    });

    it.each([null, undefined, 'x', 5, {}, { consensus_check: null }, { consensus_check: {} }, { consensus_check: { warning: 'x' } }])(
        'sin aviso válido (%j) devuelve null',
        (input) => {
            expect(extractConsensusWarning(input)).toBeNull();
        },
    );

    it('otro código no cuenta', () => {
        expect(extractConsensusWarning(basis({ ...warning, code: 'otro' }))).toBeNull();
    });

    it.each([
        ['our_value', null],
        ['our_value', 'abc'],
        ['consensus', undefined],
        ['consensus', true],
        ['consensus', 0],
        ['consensus', -3],
        ['gap_pct', ''],
        ['gap_pct', Number.POSITIVE_INFINITY],
    ])('cifra %s=%j inválida: no se inventa, se omite el aviso', (key, value) => {
        expect(extractConsensusWarning(basis({ ...warning, [key]: value }))).toBeNull();
    });

    it('rango ausente o invertido se omite pero el aviso sigue', () => {
        expect(extractConsensusWarning(basis({ ...warning, target_low: null }))).toMatchObject({ targetLow: null, targetHigh: null });
        expect(extractConsensusWarning(basis({ ...warning, target_low: 70, target_high: 64 }))).toMatchObject({ targetLow: null, targetHigh: null });
        expect(extractConsensusWarning(basis({ ...warning, target_low: 64, target_high: 64 }))).toMatchObject({ targetLow: 64, targetHigh: 64 });
    });

    it('gap 0 no es "por encima"', () => {
        expect(extractConsensusWarning(basis({ ...warning, gap_pct: 0 }))?.above).toBe(false);
    });
});

describe('consensusWarningCurrency', () => {
    it('prefiere value_currency del motor', () => {
        expect(consensusWarningCurrency({ value_currency: ' GBP ' }, 'GBp')).toBe('GBP');
    });
    it.each([null, undefined, 'x', {}, { value_currency: '' }, { value_currency: '   ' }, { value_currency: 5 }])(
        'sin unidad válida (%j) usa la de la ficha',
        (input) => {
            expect(consensusWarningCurrency(input, 'EUR')).toBe('EUR');
        },
    );
});
