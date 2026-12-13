import { describe, expect, it } from 'vitest';
import {
    flattenNavItems, isNavHubActive, isNavItemActive, isNavItemExact, sectionForRoute, showsNavSectionTitle,
    MOBILE_TAB_ITEMS, NAV_SECTIONS, ROUTE_CATALOG, type NavSection,
} from '@/lib/constants';

describe('lote 12: constants.ts, funciones de navegacion', () => {
    it('flattenNavItems aplana el catalogo e incluye los hijos', () => {
        const plano = flattenNavItems();
        const hrefs = plano.map((i) => i.href);
        expect(hrefs).toContain('/inicio');
        expect(hrefs).toContain('/research');
        expect(hrefs).toContain('/research/news'); // hijo de /research
        // Cada destino del menu lateral (principales e hijos) esta en el catalogo.
        for (const item of flattenNavItems(NAV_SECTIONS)) expect(hrefs).toContain(item.href);
    });

    it('isNavItemActive: solo el href mas largo se enciende en subrutas', () => {
        // /portfolio/intelligence es hijo del menu: se enciende el, y
        // «Cartera» queda como rama (sin segundo activo).
        expect(isNavItemActive('/portfolio/intelligence', '/portfolio/intelligence')).toBe(true);
        expect(isNavItemActive('/portfolio/intelligence', '/portfolio')).toBe(false);
        // La barra inferior movil enciende la etapa del recorrido en todas
        // sus paginas: hijas del menu y destinos principales de la etapa.
        expect(isNavHubActive('/portfolio/intelligence', '/portfolio')).toBe(true);
        expect(isNavHubActive('/mercados', '/discover')).toBe(true);
        expect(isNavHubActive('/propicks', '/discover')).toBe(true);
        expect(isNavHubActive('/screener', '/discover')).toBe(true);
        expect(isNavHubActive('/insider', '/discover')).toBe(true);
        expect(isNavHubActive('/recomendaciones', '/research')).toBe(true);
        expect(isNavHubActive('/track-record', '/research')).toBe(true);
        // Otra pestaña exacta solo se enciende a si misma, no a su hub.
        expect(isNavHubActive('/watchlist', '/discover')).toBe(false);
        expect(isNavHubActive('/watchlist', '/watchlist')).toBe(true);
        expect(isNavHubActive('/discover', '/research')).toBe(false);
        // Sin etapa a proposito: Plan (destino propio) y Alertas (campana).
        for (const tab of ['/inicio', '/discover', '/research', '/watchlist', '/portfolio']) {
            expect(isNavHubActive('/plan', tab)).toBe(false);
            expect(isNavHubActive('/alerts', tab)).toBe(false);
        }
        // Detalle de filtro guardado (URL hermana): enciende Explorar
        // acciones en el menu y Descubrir en la barra inferior.
        expect(isNavItemActive('/screeners/5', '/screener')).toBe(true);
        expect(isNavItemActive('/screeners/5', '/discover')).toBe(false);
        expect(isNavHubActive('/screeners/5', '/discover')).toBe(true);
        expect(sectionForRoute('/screeners/5')).toBe('/discover');
        expect(isNavItemActive('/research/MSFT', '/research')).toBe(true);
        expect(isNavItemActive('/research/MSFT', '/discover')).toBe(false);
    });

    it('isNavItemActive con la raiz solo en la raiz', () => {
        expect(isNavItemActive('/', '/')).toBe(true);
        expect(isNavItemActive('/inicio', '/')).toBe(false);
    });

    it('isNavItemActive: igualdad exacta y prefijo con barra en rutas del catalogo', () => {
        expect(isNavItemActive('/risk', '/risk')).toBe(true); // igualdad
        expect(isNavItemActive('/calendar/2026', '/calendar')).toBe(true); // prefijo
        expect(isNavItemActive('/calendar', '/calendar')).toBe(true);
        expect(isNavItemActive('/calendars', '/calendar')).toBe(false); // sin barra: no prefija
    });

    it('A17: menu en tres secciones con titulo y Alertas dentro, Biblioteca fuera', () => {
        expect(NAV_SECTIONS.map((section) => section.titleKey)).toEqual([
            'nav.sections.principal', 'nav.sections.analisis', 'nav.sections.senales',
        ]);
        const menu = NAV_SECTIONS.flatMap((section) => section.items.map((item) => item.href));
        expect(menu).toContain('/alerts');
        expect(menu).not.toContain('/knowledge');
        expect(menu.length).toBe(11);
        // Hijos (2026-12-13): los destinos del antiguo menu superior, sin
        // perder enlaces al quitarlo. Biblioteca sigue fuera tambien aqui.
        const hijos = NAV_SECTIONS.flatMap((section) => section.items.flatMap((item) => (item.children ?? []).map((child) => child.href)));
        expect(hijos).toEqual(expect.arrayContaining([
            '/portfolio/intelligence', '/risk', '/taxes', '/calendar', '/corporate-actions',
            '/portfolio/stress', '/portfolio/what-if', '/paper-trading',
            '/research/news', '/track-record',
            '/mercados', '/inversores', '/ownership', '/inversores/aprender',
            '/propicks/estrategias', '/dca', '/temas', '/cuellos', '/macro-calendar', '/cripto',
        ]));
        expect(hijos).not.toContain('/knowledge');
        expect(hijos).not.toContain('/research/sources');
        // Destino exacto de Analisis/Senales: solo el se enciende, no su hub.
        expect(isNavItemActive('/propicks', '/propicks')).toBe(true);
        expect(isNavItemActive('/propicks', '/discover')).toBe(false);
        expect(isNavItemActive('/alerts', '/alerts')).toBe(true);
        expect(isNavItemActive('/watchlist', '/watchlist')).toBe(true);
        expect(isNavItemActive('/watchlist', '/discover')).toBe(false);
    });

    it('barra inferior: las cinco etapas del recorrido en orden', () => {
        // Inicio -> descubrir ideas -> analizar -> seguir -> lo que tienes.
        expect(MOBILE_TAB_ITEMS.map((item) => item.href)).toEqual([
            '/inicio', '/discover', '/research', '/watchlist', '/portfolio',
        ]);
        // Cada destino principal del menu enciende exactamente una etapa,
        // salvo Plan y Alertas, sin etapa a proposito (ver isNavHubActive).
        const sinEtapa = new Set(['/plan', '/alerts']);
        for (const item of NAV_SECTIONS.flatMap((section) => section.items)) {
            const etapas = MOBILE_TAB_ITEMS.filter((tab) => isNavHubActive(item.href, tab.href));
            expect(etapas.map((tab) => tab.href), item.href).toHaveLength(sinEtapa.has(item.href) ? 0 : 1);
        }
    });

    it('isNavItemExact es igualdad estricta (para aria-current=page)', () => {
        expect(isNavItemExact('/research', '/research')).toBe(true);
        expect(isNavItemExact('/research/news', '/research')).toBe(false);
    });

    it('sectionForRoute deriva el hub del href mas largo del catalogo', () => {
        expect(sectionForRoute('/research/MSFT')).toBe('/research');
        expect(sectionForRoute('/portfolio/intelligence')).toBe('/portfolio');
        expect(sectionForRoute('/inicio')).toBe('/inicio');
        expect(sectionForRoute('/ruta-inexistente')).toBeNull();
        expect(sectionForRoute('/security')).toBeNull(); // fuera del catalogo
    });

    it('showsNavSectionTitle: solo con titleKey y mas de un destino', () => {
        const seccion: NavSection = { titleKey: 'nav.sections.principal', items: [] };
        expect(showsNavSectionTitle({ ...seccion, items: ROUTE_CATALOG[1].items })).toBe(true);
        expect(showsNavSectionTitle({ ...seccion, items: ROUTE_CATALOG[1].items.slice(0, 1) })).toBe(false);
        expect(showsNavSectionTitle({ items: ROUTE_CATALOG[1].items })).toBe(false);
    });
});
