import { describe, expect, it } from 'vitest';

import { flattenNavItems, isNavHubActive, isNavItemActive, NAV_SECTIONS, sectionForRoute } from '@/lib/constants';

describe('lote 16: sectionForRoute elige el hub del prefijo MAS largo', () => {
    it.each([
        '/inversores/conceptos',
        '/inversores/conceptos/',
        '/inversores/conceptos/circulo-de-competencia',
    ])('en %s solo se destaca Aprender; abajo ninguna pestaña (Comunidad no es Explorar)', (pathname) => {
        const active = flattenNavItems(NAV_SECTIONS).filter((item) => isNavItemActive(pathname, item.href));
        expect(active.map((item) => item.href)).toEqual(['/inversores/aprender']);
        expect(isNavHubActive(pathname, '/discover')).toBe(false);
    });

    it.each(['/inversores/conceptos-extra', '/inversores/buffett'])(
        'no captura perfiles ni rutas parecidas: %s', (pathname) => {
            expect(isNavItemActive(pathname, '/inversores')).toBe(true);
            expect(isNavItemActive(pathname, '/inversores/aprender')).toBe(false);
        },
    );

    it('/inversores/cartas es destino propio: se enciende él, no Inversores', () => {
        expect(isNavItemActive('/inversores/cartas', '/inversores/cartas')).toBe(true);
        expect(isNavItemActive('/inversores/cartas', '/inversores')).toBe(false);
    });

    it('/inversores/canales (retirada, redirige) ancla en el hub de /inversores, no en Biblioteca', () => {
        expect(sectionForRoute('/inversores/canales')).toBe('/comunidad');
    });

    it('subrutas del prefijo largo heredan su hub', () => {
        expect(sectionForRoute('/inversores/canales/agg')).toBe('/comunidad');
        expect(sectionForRoute('/portfolio/intelligence')).toBe('/portfolio');
    });

    it('/inversores solo usa el hub de /inversores', () => {
        expect(sectionForRoute('/inversores')).not.toBe('/knowledge');
        expect(sectionForRoute('/inversores')).toBe(sectionForRoute('/inversores/'));
    });

    // Auditorías 9/10/11: /plan marcaba «Cartera» como activa en la barra
    // inferior. El plan es destino propio, sin hub: no enciende Cartera ni
    // sigue encendiéndose a sí mismo.
    it('/plan cuelga del hub Estrategia: no enciende Cartera en el lateral', () => {
        expect(sectionForRoute('/plan')).toBe('/propicks/estrategias');
        expect(isNavItemActive('/plan', '/portfolio')).toBe(false);
        expect(isNavItemActive('/plan', '/plan')).toBe(true);
    });

    it('/alerts cuelga del hub Cartera: en /alerts se marca Alertas, no Watchlist (auditoría 6, hallazgo 12)', () => {
        // Antes Alertas era su propio hub en el catálogo; desde que es hija
        // de Cartera en el menú, su hub es Cartera como el de sus hermanas
        // (coherencia acordeón/barra inferior/migas, 2026-12-14).
        expect(sectionForRoute('/alerts')).toBe('/portfolio');
        expect(isNavItemActive('/alerts', '/alerts')).toBe(true);
        expect(isNavItemActive('/alerts', '/watchlist')).toBe(false);
        expect(isNavItemActive('/watchlist', '/alerts')).toBe(false);
    });
});
