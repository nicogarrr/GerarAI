import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

// La ficha no es montable en vitest: se guarda por inspección estructural.
const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');

describe('ficha: flecha «Volver a Research» solo en móvil', () => {
    it('el HistoryBackLink con la etiqueta fichaBackResearch lleva md:hidden y área táctil 44px', () => {
        const line = page.split('\n').find((l) => l.includes('HistoryBackLink className') && l.includes('research.fichaBackResearch'));
        expect(line).toBeDefined();
        const cls = /className="([^"]*)"/.exec(line!)![1].split(/\s+/);
        expect(cls).toContain('md:hidden');
        expect(cls).toContain('min-h-[44px]');
        expect(cls).not.toContain('md:min-h-0');
    });
});
