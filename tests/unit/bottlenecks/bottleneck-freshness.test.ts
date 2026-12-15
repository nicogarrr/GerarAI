// @vitest-environment node
import { describe, expect, it } from 'vitest';

import { ageDays, isStaleSignal, staleHypothesisAgeDays } from '@/lib/research/bottleneck-freshness';

const TODAY = new Date('2026-12-15T12:00:00Z');

describe('frescura de cuellos de botella', () => {
    it('una hipótesis del 18 de octubre se declara antigua en diciembre', () => {
        expect(staleHypothesisAgeDays('2026-10-18T00:00:00Z', TODAY)).toBe(58);
    });

    it('una hipótesis reciente no avisa y una fecha inválida tampoco inventa edad', () => {
        expect(staleHypothesisAgeDays('2026-12-01T00:00:00Z', TODAY)).toBeNull();
        expect(staleHypothesisAgeDays('no-es-fecha', TODAY)).toBeNull();
        expect(ageDays(null, TODAY)).toBeNull();
    });

    it('señal detectada sin novedad en 45 días (o sin fecha) es antigua', () => {
        expect(isStaleSignal('2026-10-18T00:00:00Z', TODAY)).toBe(true);
        expect(isStaleSignal('2026-12-10T00:00:00Z', TODAY)).toBe(false);
        expect(isStaleSignal(null, TODAY)).toBe(true);
    });
});
