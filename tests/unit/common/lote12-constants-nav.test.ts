import { describe, expect, it } from 'vitest';
import {
    flattenNavItems, isNavItemActive, isNavItemExact, sectionForRoute, showsNavSectionTitle,
    NAV_SECTIONS, ROUTE_CATALOG, type NavSection,
} from '@/lib/constants';

describe('lote 12: constants.ts, funciones de navegacion', () => {
    it('flattenNavItems aplana el catalogo e incluye los hijos', () => {
        const plano = flattenNavItems();
        const hrefs = plano.map((i) => i.href);
        expect(hrefs).toContain('/inicio');
        expect(hrefs).toContain('/research');
        expect(hrefs).toContain('/research/news'); // hijo de /research
        // Cada seccion del menu lateral tiene su href en el catalogo.
        for (const item of NAV_SECTIONS.flatMap((section) => section.items)) expect(hrefs).toContain(item.href);
    });

    it('isNavItemActive: solo el href mas largo se enciende en subrutas', () => {
        // /portfolio/intelligence enciende su hub, no «Cartera» a secas.
        expect(isNavItemActive('/portfolio/intelligence', '/portfolio')).toBe(true); // hub lateral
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
        // Destino exacto de Analisis/Senales: solo el se enciende, no su hub.
        expect(isNavItemActive('/propicks', '/propicks')).toBe(true);
        expect(isNavItemActive('/propicks', '/discover')).toBe(false);
        expect(isNavItemActive('/alerts', '/alerts')).toBe(true);
        expect(isNavItemActive('/watchlist', '/watchlist')).toBe(true);
        expect(isNavItemActive('/watchlist', '/discover')).toBe(false);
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
