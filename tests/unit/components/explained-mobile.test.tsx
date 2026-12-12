import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

// A24-2 P1 hover-only: las explicaciones que vivian en title= (invisibles
// en movil) pasan a Explained (boton + despliegue en linea) y el termino
// de glosario a <button> real para que el toque abra el tooltip.
const read = (path: string) => readFileSync(path, 'utf8');

describe('A24-2: explicaciones visibles en movil, no solo hover', () => {
    it('Explained es boton con aria-expanded y objetivo tactil 44px', () => {
        const src = read('components/ui/explained.tsx');
        expect(src).toContain('aria-expanded={open}');
        expect(src).toContain('min-h-11');
        expect(src).not.toContain('title=');
    });

    it('indice research: motivo/margen/capas sin title hover y sin boton dentro de enlace', () => {
        const src = read('app/(root)/research/page.tsx');
        expect(src).not.toContain("title={t('research.reasonTitle')}");
        expect(src).not.toContain("title={t('research.marginTitle')}");
        expect(src).not.toContain("title={t('research.layersTitle')}");
        expect(src).toContain('explanation={t(\'research.reasonTitle\')}');
    });

    it('watchlist: el rank de valor explica a un toque', () => {
        const src = read('app/(root)/watchlist/page.tsx');
        expect(src).not.toContain('title={rankTitle(rank)}');
        expect(src).toContain('explanation={rankTitle(rank)}');
    });

    it('GlossaryTerm dispara con button, no span tabIndex', () => {
        const src = read('components/GlossaryTerm.tsx');
        expect(src).toContain('<button');
        expect(src).not.toContain('tabIndex={0}');
    });
});
