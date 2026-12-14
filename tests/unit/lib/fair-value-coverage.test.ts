import { describe, expect, it } from 'vitest';
import { fairValueCoverage, type HoldingFairValue } from '@/lib/portfolio/holding-signals';

const fair = { value: 10 } as HoldingFairValue;

describe('fairValueCoverage (denominador único Cartera/Inicio)', () => {
    it('cuenta símbolos únicos con cantidad > 0, sin caja ni duplicadas', () => {
        const coverage = fairValueCoverage(
            [
                { symbol: 'AAA', quantity: 1 },
                { symbol: 'aaa', quantity: 2 },
                { symbol: 'BBB', quantity: 1 },
                { symbol: 'CCC', quantity: 0 },
                { symbol: 'DDD' },
            ],
            { AAA: fair },
        );
        expect(coverage).toEqual({ withFairValue: 1, total: 3, missing: ['BBB', 'DDD'] });
    });

    it('sin valores justos cargados no inventa numerador', () => {
        expect(fairValueCoverage([{ symbol: 'AAA', quantity: 1 }], null))
            .toEqual({ withFairValue: 0, total: 1, missing: ['AAA'] });
        expect(fairValueCoverage([], {})).toEqual({ withFairValue: 0, total: 0, missing: [] });
    });
});
