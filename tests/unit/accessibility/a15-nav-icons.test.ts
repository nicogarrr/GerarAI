import { describe, expect, it } from 'vitest';

import { NAV_SECTIONS, flattenNavItems } from '@/lib/constants';

// A15 UX fina: #8040 separó Recomendaciones/ProPicks en el menú principal,
// pero Descubrir seguía repitiendo LineChart (Screener, Mercados, Temas) y
// CalendarDays (DCA, Calendario macro). Dos destinos que se ven juntos no
// deben compartir icono: es la pista visual de escaneo.

describe('A15: iconos únicos donde se ven juntos', () => {
    it('menú principal sin iconos repetidos', () => {
        const icons = NAV_SECTIONS.flatMap((section) => section.items.map((item) => item.icon));
        expect(new Set(icons).size).toBe(icons.length);
    });

    it('cada hub del catalogo sin iconos repetidos entre destinos', () => {
        const byHub = new Map<string, unknown[]>();
        for (const item of flattenNavItems()) {
            if (!item.hub) continue;
            byHub.set(item.hub, [...(byHub.get(item.hub) ?? []), item.icon]);
        }
        for (const [hub, icons] of byHub) {
            expect(new Set(icons).size, `hub ${hub}`).toBe(icons.length);
        }
    });

    it('los hijos de cada destino del menu sin iconos repetidos entre si', () => {
        for (const section of NAV_SECTIONS) {
            for (const item of section.items) {
                const icons = (item.children ?? []).map((child) => child.icon);
                expect(new Set(icons).size, `hijos de ${item.href}`).toBe(icons.length);
            }
        }
    });
});
