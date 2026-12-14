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
        // La barra inferior movil si enciende el hub en paginas hijas.
        expect(isNavHubActive('/portfolio/intelligence', '/portfolio')).toBe(true);
        // Hubs sin pestaña propia (Mercados, Comunidad, Estrategia): ninguna
        // pestaña activa, nunca una falsa (Comunidad no es Explorar ni
        // Estrategia es Cartera).
        // Alertas tampoco: tiene campana propia en la cabecera y no debe
        // encender «Cartera» en el móvil por colgar de su hub en el lateral.
        for (const path of ['/mercados', '/macro-calendar', '/comunidad', '/inversores/cartas', '/propicks/estrategias', '/plan', '/dca', '/alerts']) {
            expect(MOBILE_TAB_ITEMS.filter((tab) => isNavHubActive(path, tab.href)), path).toEqual([]);
        }
        expect(isNavHubActive('/propicks', '/discover')).toBe(true); // hijo de Explorar: enciende su pestaña
        expect(isNavHubActive('/screener', '/discover')).toBe(true);
        expect(isNavHubActive('/insider', '/discover')).toBe(true);
        expect(isNavHubActive('/recomendaciones', '/research')).toBe(true);
        // Otra pestaña exacta solo se enciende a si misma, no a su hub.
        expect(isNavHubActive('/watchlist', '/discover')).toBe(false);
        expect(isNavHubActive('/watchlist', '/watchlist')).toBe(true);
        // Detalle de filtro guardado (URL hermana /screeners/[id]).
        expect(isNavItemActive('/screeners/5', '/screener')).toBe(true);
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

    it('siete hubs principales sin titulo de seccion, Biblioteca hija de Investigacion', () => {
        expect(NAV_SECTIONS.map((section) => section.titleKey)).toEqual([undefined]);
        const menu = NAV_SECTIONS.flatMap((section) => section.items.map((item) => item.href));
        expect(menu).toEqual([
            '/inicio', '/portfolio', '/discover', '/mercados', '/research', '/propicks/estrategias', '/comunidad',
        ]);
        expect(menu).not.toContain('/knowledge');
        // Hijos (2026-12-13): los destinos del antiguo menu superior, sin
        // perder enlaces al quitarlo. Biblioteca entra como hija de
        // Investigacion en el lateral (orden de Nicolas, 2026-12-14).
        const hijos = NAV_SECTIONS.flatMap((section) => section.items.flatMap((item) => (item.children ?? []).map((child) => child.href)));
        expect(hijos).toEqual(expect.arrayContaining([
            '/portfolio/intelligence', '/risk', '/taxes', '/calendar', '/corporate-actions',
            '/portfolio/stress', '/portfolio/what-if', '/portfolio/laboratorio', '/alerts',
            '/screener', '/propicks', '/insider', '/watchlist',
            '/ownership', '/temas', '/cuellos', '/inversores', '/inversores/cartas', '/inversores/aprender',
            '/hoy', '/resumenes', '/macro-calendar', '/cripto',
            '/research/news', '/recomendaciones', '/track-record', '/knowledge',
            '/plan', '/dca',
        ]));
        // 7 hubs + 29 hijos: Hoy y Resúmenes también cuelgan de Mercados.
        expect(menu.length + hijos.length).toBe(36);
        expect(new Set([...menu, ...hijos]).size).toBe(36);
        expect(hijos).not.toContain('/paper-trading');
        expect(sectionForRoute('/knowledge')).toBe('/research');
        expect(hijos).not.toContain('/research/sources');
        // Hijo exacto: solo el se enciende en el menu, no su hub.
        expect(isNavItemActive('/propicks', '/propicks')).toBe(true);
        expect(isNavItemActive('/propicks', '/discover')).toBe(false);
        expect(isNavItemActive('/alerts', '/alerts')).toBe(true);
        expect(isNavItemActive('/watchlist', '/watchlist')).toBe(true);
        expect(isNavItemActive('/watchlist', '/discover')).toBe(false);
    });

    it('barra inferior: las cinco etapas del recorrido en orden', () => {
        expect(MOBILE_TAB_ITEMS.map((item) => item.href)).toEqual([
            '/inicio', '/discover', '/research', '/watchlist', '/portfolio',
        ]);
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
