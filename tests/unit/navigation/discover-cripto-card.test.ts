import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

import { flattenNavItems } from '@/lib/constants';

// /cripto ya sirve datos con fuente y hora y estaba en el menú y el buscador;
// esconder solo su tarjeta de Descubrir (y describirla como promesa
// condicionada a una licencia) contradecía la página viva. Ahora Explorar
// es el índice real de su hub (HubChildren sobre NAV_SECTIONS, sin
// curaduría que esconda hijos) y Cripto se queda como tarjeta extra.
describe('Descubrir: tarjeta de Cripto', () => {
    it('cripto está en el catálogo con descripción', () => {
        const cripto = flattenNavItems().find((item) => item.href === '/cripto');
        expect(cripto?.descriptionKey).toBe('nav.descriptions.cripto');
    });

    it('Explorar enlaza todos sus hijos y conserva Cripto como extra, sin lista de ocultos', () => {
        const source = readFileSync('app/(root)/discover/page.tsx', 'utf8');
        expect(source).not.toContain('DISCOVER_HIDDEN_TOOLS');
        expect(source).toContain('<HubChildren hubHref="/discover"');
        expect(source).toContain("'/cripto'");
    });
});
