import { describe, expect, it } from 'vitest';

import {
    flattenNavItems,
    isNavHubActive,
    MOBILE_TAB_ITEMS,
    navHubForPathname,
    NAV_SECTIONS,
    sectionForRoute,
} from '@/lib/constants';
import { buildCrumbs } from '@/lib/nav/build-crumbs';

// Coherencia navegación/hubs (2026-12-14): el acordeón lateral lee el árbol
// del menú, la barra inferior y las migas leen el hub del catálogo. Si un
// hijo declara otro hub en el catálogo (Watchlist y Alertas eran su propio
// hub; Cripto y Calendario macro colgaban de Explorar siendo hijos de
// Mercados), cada superficie cuenta una historia distinta de dónde estás.
// Y /search, enlazada desde Biblioteca, ficha y watchlist, no estaba en
// el catálogo: barra inferior sin activo, acordeón cerrado y migas en
// solo «Inicio». (/deals sigue fuera a propósito: flag apagado, ver
// CATALOG_EXCEPTIONS en scripts/nav-cleanup-guard.test.ts.)
const hubs = NAV_SECTIONS.flatMap((section) => section.items);
const catalog = flattenNavItems();
const catalogByHref = new Map(catalog.map((item) => [item.href, item]));

describe('coherencia hub del menú ↔ hub del catálogo', () => {
    it('cada hub del menú es su propio hub en el catálogo', () => {
        for (const hub of hubs) {
            expect(catalogByHref.get(hub.href)?.hub, hub.href).toBe(hub.href);
        }
    });

    it('cada hijo del menú declara en el catálogo el hub de su padre', () => {
        for (const hub of hubs) {
            for (const child of hub.children ?? []) {
                expect(catalogByHref.get(child.href)?.hub, child.href).toBe(hub.href);
                expect(sectionForRoute(child.href), child.href).toBe(hub.href);
                expect(navHubForPathname(child.href), child.href).toBe(hub.href);
            }
        }
    });

    it('ningún destino del catálogo declara un hub que no sea del menú', () => {
        const hubHrefs = new Set(hubs.map((hub) => hub.href));
        for (const item of catalog) {
            if (item.hub === null || item.hub === undefined) continue;
            expect(hubHrefs.has(item.hub), `${item.href} -> ${item.hub}`).toBe(true);
        }
    });

    it('la barra inferior enciende su pestaña o ninguna, nunca una falsa', () => {
        const tabHrefs = new Set(MOBILE_TAB_ITEMS.map((tab) => tab.href));
        for (const item of catalog) {
            if (item.href.includes('?')) continue; // pestaña interna de Cartera
            const active = MOBILE_TAB_ITEMS.filter((tab) => isNavHubActive(item.href, tab.href));
            // La pestaña exacta manda (Watchlist); si no, el hub solo si tiene
            // pestaña propia. Mercados/Estrategia/Comunidad y apoyo: ninguna.
            // Alertas tampoco: campana propia en cabecera, no enciende Cartera.
            // Biblioteca tampoco: destino propio, no enciende Investigación.
            const expected = item.href === '/alerts' || item.href === '/knowledge'
                ? []
                : tabHrefs.has(item.href)
                ? [item.href]
                : item.hub != null && tabHrefs.has(item.hub)
                    ? [item.hub]
                    : [];
            expect(active.map((tab) => tab.href), item.href).toEqual(expected);
        }
    });

    it('/search ya tiene hub, pestaña inferior y migas', () => {
        expect(sectionForRoute('/search')).toBe('/research');
        expect(navHubForPathname('/search')).toBe('/research');
        expect(isNavHubActive('/search', '/research')).toBe(true);
        expect(buildCrumbs('/search').at(-1)).toEqual({ href: '/search', labelKey: 'search.title' });
    });

    it('/knowledge-graph cuelga de Biblioteca sin entrar en catálogo ni menú', () => {
        // Enlazado solo desde KnowledgeHubTabs (A22): fuera del catálogo
        // no salía en el buscador, pero también dejaba acordeón cerrado,
        // barra inferior sin activo y migas en solo «Inicio». El subtree
        // de Biblioteca lo sitúa sin duplicarlo en ninguna superficie.
        expect(catalogByHref.has('/knowledge-graph')).toBe(false);
        expect(sectionForRoute('/knowledge-graph')).toBe('/research');
        expect(navHubForPathname('/knowledge-graph')).toBe('/research');
        expect(isNavHubActive('/knowledge-graph', '/research')).toBe(false);
        expect(buildCrumbs('/knowledge-graph').map((crumb) => crumb.href)).toEqual([
            '/inicio', '/research', '/knowledge',
        ]);
    });
});
