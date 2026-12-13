import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

import { flattenNavItems } from '@/lib/constants';

// /cripto ya sirve datos con fuente y hora y estaba en el menú y el buscador;
// esconder solo su tarjeta de Descubrir (y describirla como promesa
// condicionada a una licencia) contradecía la página viva.
describe('Descubrir: tarjeta de Cripto', () => {
    it('cripto está en el catálogo del hub Descubrir con descripción', () => {
        const cripto = flattenNavItems().find((item) => item.href === '/cripto');
        expect(cripto?.hub).toBe('/discover');
        expect(cripto?.descriptionKey).toBe('nav.descriptions.cripto');
    });

    it('la curaduría de Descubrir ya no esconde /cripto', () => {
        const source = readFileSync('app/(root)/discover/page.tsx', 'utf8');
        const hidden = source.match(/DISCOVER_HIDDEN_TOOLS = new Set\(\[([^\]]*)\]\)/)?.[1] ?? '';
        expect(hidden).not.toContain('/cripto');
        expect(hidden).toContain('/mercados');
    });
});
