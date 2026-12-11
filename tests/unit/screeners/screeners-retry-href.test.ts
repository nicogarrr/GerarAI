import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const page = readFileSync('app/(root)/screeners/page.tsx', 'utf8');

// El «Reintentar» del error de fórmula debe conservar el filtro y la página
// (la URL completa del listado): un router.refresh() o un enlace a
// /screeners pelado haría repetir la búsqueda desde cero.
describe('screeners: el reintento conserva filtro y página', () => {
    it('DegradedState recibe la URL del listado con su página', () => {
        expect(page).toContain('retryHref={resultsPageHref(requestedPage)}');
    });
});
