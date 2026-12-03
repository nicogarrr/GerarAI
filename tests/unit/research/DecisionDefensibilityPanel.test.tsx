import { describe, expect, it } from 'vitest';

import {
    isInferredCatalyst,
    summarizeDefensibility,
} from '@/lib/research/defensibility';

describe('DecisionDefensibilityPanel: clasificación', () => {
    it('marca como inferido lo estimado y las fuentes de cadencia', () => {
        expect(isInferredCatalyst({ source: 'sec_filing_cadence', estimated: true })).toBe(true);
        expect(isInferredCatalyst({ source: 'earnings_cadence' })).toBe(true);
        expect(isInferredCatalyst({ source: 'usaspending', estimated: false })).toBe(false);
        expect(isInferredCatalyst({ source: 'earnings_calendar', confirmed: true })).toBe(false);
    });

    it('defendible exige valoración publicable y al menos un catalizador real', () => {
        const real = { label: 'Fin de contrato', date: '2027-03-31', source: 'usaspending' };
        const inferred = { label: 'Resultados', date: '2027-01-27', source: 'sec_filing_cadence', estimated: true };
        const summary = summarizeDefensibility([real, inferred], true);
        expect(summary.verdict).toBe('strong');
        expect(summary.real).toHaveLength(1);
        expect(summary.inferred).toHaveLength(1);
    });

    it('parcial si la valoración es publicable pero todo es inferido; débil si no es publicable', () => {
        const inferred = { label: 'Resultados', date: '2027-01-27', source: 'sec_filing_cadence', estimated: true };
        expect(summarizeDefensibility([inferred], true).verdict).toBe('partial');
        expect(summarizeDefensibility([inferred], false).verdict).toBe('weak');
        expect(summarizeDefensibility([], true).verdict).toBe('partial');
    });
});
