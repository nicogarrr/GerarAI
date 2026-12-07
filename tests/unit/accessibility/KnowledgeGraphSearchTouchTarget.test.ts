import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

// El buscador del grafo llevaba h-10 explícito (40 px) en móvil.
describe('KnowledgeGraphCanvas: buscador con 44 px en móvil', () => {
    it('el Input kg-search lleva max-sm:h-11 y no queda en h-10 fijo', () => {
        const src = readFileSync('components/knowledge-graph/KnowledgeGraphCanvas.tsx', 'utf8');
        const m = src.match(/<Input\s[^>]*?data-testid="kg-search"[\s\S]*?\/>|<Input\s+autoComplete="off"[\s\S]*?data-testid="kg-search"/);
        expect(m).not.toBeNull();
        const cls = m![0].match(/className="([^"]*)"/)![1];
        expect(cls).toMatch(/\bmax-sm:h-11\b/);
    });
});
