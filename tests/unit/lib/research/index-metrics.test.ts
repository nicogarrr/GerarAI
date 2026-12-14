import { describe, expect, it } from 'vitest';
import {
    researchIndexMargin,
    researchIndexMarginWithheld,
    type ResearchIndexSnapshot,
} from '@/lib/research/index-metrics';

function snapshot(margin: string | number | null, status: string | null): ResearchIndexSnapshot {
    return {
        latest_thesis: { status: 'published', margin_of_safety: margin, margin_of_safety_status: status },
        valuation_summary: { status: 'ok', margin_of_safety: null, margin_of_safety_status: null },
    } as unknown as ResearchIndexSnapshot;
}

describe('researchIndexMargin: banda creíble 0,2x-5x', () => {
    it('no publica extremos fuera de banda (CRWV/AMD -776 %)', () => {
        expect(researchIndexMargin(snapshot(-7.76, 'verified'))).toBeNull();
        expect(researchIndexMargin(snapshot(0.96, 'verified'))).toBeNull();
    });

    it('publica dentro de banda y acota la vista a ≤ -100 %', () => {
        expect(researchIndexMargin(snapshot(-0.716, 'verified'))).toMatchObject({
            value: -0.716,
            displayValue: -0.716,
            capped: false,
        });
        expect(researchIndexMargin(snapshot(-2.5, 'indicative'))).toMatchObject({
            value: -2.5,
            displayValue: -1,
            capped: true,
            indicative: true,
        });
    });

    it('una fuente fuera de banda no invalida la otra', () => {
        const mixed = {
            latest_thesis: { status: 'published', margin_of_safety: -7.76, margin_of_safety_status: 'verified' },
            valuation_summary: { status: 'ok', margin_of_safety: 0.2, margin_of_safety_status: 'verified' },
        } as unknown as ResearchIndexSnapshot;
        expect(researchIndexMargin(mixed)?.value).toBe(0.2);
        expect(researchIndexMarginWithheld(mixed)).toBeNull();
    });
});

describe('researchIndexMarginWithheld: motivo para la (i)', () => {
    it('declara out_of_band cuando hay cifra conocida fuera de banda', () => {
        expect(researchIndexMarginWithheld(snapshot('-7.76', 'verified'))).toBe('out_of_band');
        expect(researchIndexMarginWithheld(snapshot(0.96, 'indicative'))).toBe('out_of_band');
    });

    it('distingue convención desconocida de ausencia de dato', () => {
        expect(researchIndexMarginWithheld(snapshot(0.2, 'unknown_convention'))).toBe('unknown_convention');
        expect(researchIndexMarginWithheld(snapshot(null, null))).toBe('missing');
    });

    it('es null cuando el margen sí se publica', () => {
        expect(researchIndexMarginWithheld(snapshot(0.2, 'verified'))).toBeNull();
    });
});
