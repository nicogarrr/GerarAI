import { describe, expect, it } from 'vitest';
import { fairValueCoverage, isPublishableFairValue, mapFairValues, type HoldingFairValue } from '@/lib/portfolio/holding-signals';

const fair = {
    value: 10, source: 'motor', label: 'Motor', asOf: null, currency: 'EUR', publishable: true,
} as HoldingFairValue;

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
        expect(coverage).toEqual({ withFairValue: 1, withValue: 1, total: 3, missing: ['BBB', 'DDD'], indicative: [] });
    });

    it('sin valores justos cargados no inventa numerador', () => {
        expect(fairValueCoverage([{ symbol: 'AAA', quantity: 1 }], null))
            .toEqual({ withFairValue: 0, withValue: 0, total: 1, missing: ['AAA'], indicative: [] });
        expect(fairValueCoverage([], {})).toEqual({ withFairValue: 0, withValue: 0, total: 0, missing: [], indicative: [] });
    });
});

describe('0 de 7 con orientativos: ni suma ni se presenta como publicable', () => {
    const holdings = ['AAA', 'BBB', 'CCC', 'DDD', 'EEE', 'FFF', 'GGG']
        .map((symbol) => ({ symbol, quantity: 1 }));
    const fv = (over: Partial<HoldingFairValue>): HoldingFairValue => ({ ...fair, ...over });

    it('orientativo, antiguo, fuera de banda y fuente orientativa «publicable» dan 0/7 declarado', () => {
        const out = fairValueCoverage(holdings, {
            AAA: fv({ source: 'motor_orientativo', publishable: false }),
            BBB: fv({ source: 'motor_orientativo', publishable: true }),
            CCC: fv({ stale: true }),
            DDD: fv({ plausibilityWarning: { message: 'fuera de banda', ratioToPrice: 4, band: [0.2, 5] } }),
            EEE: fv({ publishable: false }),
            // FFF/GGG sin cifra: ni publicables ni orientativos.
        });
        expect(out.withFairValue).toBe(0);
        // Titular honesto: hay cifra enseñada en 5 filas (como en la ficha);
        // «0 de 7» era falso. Lo publicable vigente sigue siendo 0.
        expect(out.withValue).toBe(5);
        expect(out.total).toBe(7);
        expect(out.indicative).toEqual(['AAA', 'BBB', 'CCC', 'DDD', 'EEE']);
        expect(out.withFairValue + out.missing.length).toBe(out.total);
    });

    it('el predicado único coincide con la cobertura en cada caso', () => {
        expect(isPublishableFairValue(fv({}))).toBe(true);
        expect(isPublishableFairValue(fv({ source: 'motor_orientativo', publishable: true }))).toBe(false);
        expect(isPublishableFairValue(fv({ stale: true }))).toBe(false);
        expect(isPublishableFairValue(fv({
            plausibilityWarning: { message: 'fuera de banda', ratioToPrice: 4, band: [0.2, 5] },
        }))).toBe(false);
        expect(isPublishableFairValue(null)).toBe(false);
    });

    it('mapFairValues degrada la fuente orientativa aunque el backend diga publishable', () => {
        const mapped = mapFairValues({
            items: {
                AAA: { value: 10, source: 'motor_orientativo', publishable: true, label: 'Motor (orientativo)' },
                BBB: { value: 10, source: 'motor', publishable: true, label: 'Motor' },
            },
        });
        expect(mapped.AAA.publishable).toBe(false);
        expect(mapped.BBB.publishable).toBe(true);
    });
});
