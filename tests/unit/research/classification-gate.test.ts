import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { classificationBlocksRender } from '@/lib/research/classification-gate';

describe('classificationBlocksRender', () => {
    it('defecto y all + relevance no bloquean', () => {
        expect(classificationBlocksRender('mine', 'relevance')).toBe(false);
        expect(classificationBlocksRender('all', 'relevance')).toBe(false);
    });
    it('scope valuable bloquea con cualquier orden', () => {
        for (const sort of ['relevance', 'margin', 'valuation', 'coverage'] as const) {
            expect(classificationBlocksRender('valuable', sort)).toBe(true);
        }
    });
    it('los ordenes por snapshot bloquean en cualquier ambito', () => {
        for (const scope of ['mine', 'all'] as const) {
            for (const sort of ['margin', 'valuation', 'coverage'] as const) {
                expect(classificationBlocksRender(scope, sort)).toBe(true);
            }
        }
    });
});

describe('cableado en /research', () => {
    const page = readFileSync('app/(root)/research/page.tsx', 'utf8');
    it('solo espera la clasificacion si bloquea y difiere el contador en Suspense', () => {
        expect(page).toMatch(/const classification = blocking \? await classificationPromise : emptyClassification;/);
        expect(page).toMatch(/classificationBlocksRender\(scope, sort\)/);
        expect(page).toMatch(/tab\.scope === 'valuable' && deferValuableCount \? \(\s*<Suspense/);
        expect(page).toMatch(/<ValuableCount classificationPromise=\{classificationPromise\}[^>]*mode="count"/);
    });
    it('el contador diferido nunca muestra un cero falso mientras carga', () => {
        expect(page).toMatch(/fallback=\{<span aria-label=[^>]*animate-pulse/);
        expect(page).toMatch(/const valuableCount = valuableAvailable && blocking \? valuableTickers\.size : null;/);
    });
});
