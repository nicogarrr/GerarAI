import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

import { NAV_SECTIONS, flattenNavItems } from '@/lib/constants';

// /cripto sirve datos con fuente y hora y es hija del hub Mercados: vive en
// el menú, el buscador y el índice de /mercados. Explorar (HubChildren sobre
// NAV_SECTIONS) solo enlaza sus propios hijos: sin curaduría que esconda
// hijos ni tarjetas extra de otro hub (la de Cripto duplicaba el índice de
// Mercados).
describe('Descubrir: tarjeta de Cripto', () => {
    it('cripto está en el catálogo con descripción', () => {
        const cripto = flattenNavItems().find((item) => item.href === '/cripto');
        expect(cripto?.descriptionKey).toBe('nav.descriptions.cripto');
    });

    it('Explorar enlaza todos sus hijos sin lista de ocultos ni extras de otro hub', () => {
        const source = readFileSync('app/(root)/discover/page.tsx', 'utf8');
        expect(source).not.toContain('DISCOVER_HIDDEN_TOOLS');
        expect(source).toContain('<HubChildren hubHref="/discover"');
        expect(source).not.toContain("'/cripto'");
        const items = NAV_SECTIONS.flatMap((section) => section.items);
        expect(items.find((item) => item.href === '/discover')?.children?.some((child) => child.href === '/cripto') ?? false).toBe(false);
    });

    it('Cripto sigue enlazada como hija del hub Mercados', () => {
        const items = NAV_SECTIONS.flatMap((section) => section.items);
        expect(items.find((item) => item.href === '/mercados')?.children?.some((child) => child.href === '/cripto')).toBe(true);
        const mercados = readFileSync('app/(root)/mercados/page.tsx', 'utf8');
        expect(mercados).toContain('hubHref="/mercados"');
    });
});
