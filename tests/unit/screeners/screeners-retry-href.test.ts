import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const page = readFileSync('components/screeners/ScreenersWorkspace.tsx', 'utf8');

// The generic failures refresh the current route; recreating a URL could
// drop unknown or repeated query parameters and a same-URL Link can be cached.
describe('screeners: el reintento conserva la URL completa', () => {
    it('los avisos de ejecución, filtros guardados y constructor no fuerzan un enlace de reintento', () => {
        const states = page.match(/<DegradedState\b[\s\S]*?\/>/g) ?? [];
        expect(states).toHaveLength(3);
        for (const state of states) expect(state).not.toContain('retryHref');
    });
});
