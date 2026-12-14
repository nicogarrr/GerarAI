import { describe, expect, it } from 'vitest';

import { researchIndexMargin, type ResearchIndexSnapshot } from '@/lib/research/index-metrics';

function snapshot(
    thesisMargin: number | null,
    summaryMargin: number | null = null,
    status = 'verified',
): ResearchIndexSnapshot {
    return {
        latest_thesis: thesisMargin === null
            ? null
            : { status: 'published', margin_of_safety: thesisMargin, margin_of_safety_status: status },
        valuation_summary: {
            status: 'ok',
            margin_of_safety: summaryMargin,
            margin_of_safety_status: summaryMargin === null ? null : status,
        },
    } as ResearchIndexSnapshot;
}

describe('researchIndexMargin', () => {
    it('no publica márgenes fuera de la banda 0,2x-5x (AMD/CRWV -776 %)', () => {
        expect(researchIndexMargin(snapshot(-7.766))).toBeNull();
        expect(researchIndexMargin(snapshot(0.96))).toBeNull();
    });

    it('prueba la segunda fuente si la primera está fuera de banda', () => {
        expect(researchIndexMargin(snapshot(-7.766, 0.25))?.value).toBe(0.25);
    });

    it('acota la presentación a -100 % sin perder el valor de orden', () => {
        const margin = researchIndexMargin(snapshot(-1.28));
        expect(margin?.value).toBe(-1.28);
        expect(margin?.displayValue).toBe(-1);
        expect(margin?.capped).toBe(true);
    });

    it('un margen dentro de banda se pinta tal cual (AAPL -71,6 %)', () => {
        const margin = researchIndexMargin(snapshot(-0.716));
        expect(margin?.displayValue).toBe(-0.716);
        expect(margin?.capped).toBe(false);
    });

    it('sin convención conocida no hay margen', () => {
        expect(researchIndexMargin(snapshot(0.3, null, 'unknown_convention'))).toBeNull();
    });
});
