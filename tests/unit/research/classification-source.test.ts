import { describe, expect, it } from 'vitest';
import {
    classificationCacheScope,
    classificationMode,
    visibleNeedsFullSnapshot,
} from '@/lib/research/classification-source';

describe('classificationMode', () => {
    it('solo el orden por cobertura necesita el snapshot completo (research_health)', () => {
        expect(classificationMode('coverage')).toBe('full');
        for (const sort of ['relevance', 'margin', 'valuation'] as const) {
            expect(classificationMode(sort)).toBe('lean');
        }
    });
});

describe('visibleNeedsFullSnapshot', () => {
    const base = { unreadable: false, classified: true, hasThesis: true } as const;
    it('lean: un ticker clasificado con tesis SIEMPRE pide el completo (falta research_health)', () => {
        expect(visibleNeedsFullSnapshot({ ...base, mode: 'lean' })).toBe(true);
    });
    it('full: reutiliza el clasificado', () => {
        expect(visibleNeedsFullSnapshot({ ...base, mode: 'full' })).toBe(false);
    });
    it('no legible siempre se reintenta', () => {
        expect(visibleNeedsFullSnapshot({ ...base, mode: 'full', unreadable: true })).toBe(true);
        expect(visibleNeedsFullSnapshot({ ...base, mode: 'lean', unreadable: true })).toBe(true);
    });
    it('sin tesis conocida no pide; tesis desconocida (null) si pide', () => {
        expect(visibleNeedsFullSnapshot({ mode: 'lean', unreadable: false, classified: false, hasThesis: false })).toBe(false);
        expect(visibleNeedsFullSnapshot({ mode: 'full', unreadable: false, classified: false, hasThesis: false })).toBe(false);
        expect(visibleNeedsFullSnapshot({ mode: 'lean', unreadable: false, classified: false, hasThesis: null })).toBe(true);
        expect(visibleNeedsFullSnapshot({ mode: 'full', unreadable: false, classified: false, hasThesis: true })).toBe(true);
    });
});

describe('classificationCacheScope', () => {
    it('separa por modo y por usuario', () => {
        expect(classificationCacheScope(7, 'lean')).toBe('7:lean');
        expect(classificationCacheScope(7, 'full')).toBe('7:full');
        expect(classificationCacheScope(7, 'lean')).not.toBe(classificationCacheScope(8, 'lean'));
    });
});
