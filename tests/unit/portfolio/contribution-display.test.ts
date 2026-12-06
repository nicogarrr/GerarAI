import { describe, expect, it } from 'vitest';
import { contributionShareToShow, isPartialContribution, missingReasonCounts } from '@/lib/portfolio/contribution-display';

describe('isPartialContribution', () => {
    it.each([[{ positions: 6, with_contribution: 1 }, true], [{ positions: 6, with_contribution: 6 }, false], [{ positions: 0, with_contribution: 0 }, false], [{ positions: 1, with_contribution: 0 }, true]])('%j → %s', (coverage, expected) => {
        expect(isPartialContribution(coverage)).toBe(expected);
    });
});
describe('contributionShareToShow', () => {
    it('cobertura parcial: null aunque el backend diga 1 (100 %)', () => {
        expect(contributionShareToShow(1, { positions: 6, with_contribution: 1 })).toBeNull();
    });
    it('cobertura total: el del backend, incluido un 0 legítimo', () => {
        expect(contributionShareToShow(0.4, { positions: 2, with_contribution: 2 })).toBe(0.4);
        expect(contributionShareToShow(0, { positions: 2, with_contribution: 2 })).toBe(0);
    });
    it('null, undefined, NaN e Infinity dan null, nunca 0', () => {
        for (const bad of [null, undefined, Number.NaN, Number.POSITIVE_INFINITY]) expect(contributionShareToShow(bad, { positions: 2, with_contribution: 2 })).toBeNull();
    });
});
describe('missingReasonCounts', () => {
    it('la frecuencia manda sobre el orden alfabético y de inserción', () => {
        const rows = [
            { contribution_pnl: null, reason: 'a' },
            { contribution_pnl: null, reason: 'z' }, { contribution_pnl: null, reason: 'z' }, { contribution_pnl: null, reason: 'z' },
            { contribution_pnl: null, reason: 'm' }, { contribution_pnl: null, reason: 'b' },
        ];
        expect(missingReasonCounts(rows, 'x')).toEqual([{ reason: 'z', count: 3 }, { reason: 'a', count: 1 }, { reason: 'b', count: 1 }, { reason: 'm', count: 1 }]);
    });
    it('cuenta solo filas sin P&L, de más a menos frecuente, empate alfabético', () => {
        const rows = [
            { contribution_pnl: null, reason: 'b' }, { contribution_pnl: null, reason: 'a' }, { contribution_pnl: null, reason: 'a' },
            { contribution_pnl: 0, reason: 'a' }, { contribution_pnl: 5, reason: null }, { contribution_pnl: null, reason: 'c' },
        ];
        expect(missingReasonCounts(rows, 'x')).toEqual([{ reason: 'a', count: 2 }, { reason: 'b', count: 1 }, { reason: 'c', count: 1 }]);
    });
    it('motivo vacío, en blanco o ausente usa el de reserva; sin faltantes devuelve []', () => {
        expect(missingReasonCounts([{ contribution_pnl: null, reason: '' }, { contribution_pnl: null, reason: '  ' }, { contribution_pnl: null }], 'x')).toEqual([{ reason: 'x', count: 3 }]);
        expect(missingReasonCounts([{ contribution_pnl: 1, reason: null }], 'x')).toEqual([]);
        expect(missingReasonCounts([], 'x')).toEqual([]);
    });
});
