import { describe, expect, it } from 'vitest';

import { isNavItemActive, sectionForRoute } from '@/lib/constants';

describe('lote 16: sectionForRoute elige el hub del prefijo MAS largo', () => {
    it('rutas retiradas de inversores heredan el hub de /inversores, no Biblioteca', () => {
        // Canales/Vídeos se retiraron (2026-12-13) y redirigen; ya no son
        // hijos de catálogo con hub propio.
        expect(sectionForRoute('/inversores/canales')).toBe('/discover');
        expect(sectionForRoute('/inversores/videos')).toBe('/discover');
    });

    it('subrutas heredan el hub del prefijo de catálogo', () => {
        expect(sectionForRoute('/inversores/ackman')).toBe('/discover');
        expect(sectionForRoute('/research/news')).toBe('/research');
    });

    it('/inversores solo usa el hub de /inversores', () => {
        expect(sectionForRoute('/inversores')).not.toBe('/knowledge');
        expect(sectionForRoute('/inversores')).toBe(sectionForRoute('/inversores/'));
    });

    // Auditorías 9/10/11: /plan marcaba «Cartera» como activa en la barra
    // inferior. El plan es destino propio, sin hub: no enciende Cartera ni
    // pinta el subnav de Cartera, pero sigue encendiéndose a sí mismo.
    it('/plan no tiene hub: no enciende Cartera', () => {
        expect(sectionForRoute('/plan')).toBeNull();
        expect(isNavItemActive('/plan', '/portfolio')).toBe(false);
        expect(isNavItemActive('/plan', '/plan')).toBe(true);
    });

    it('/alerts tiene hub propio: en /alerts se marca Alertas, no Watchlist (auditoría 6, hallazgo 12)', () => {
        expect(sectionForRoute('/alerts')).toBe('/alerts');
        expect(isNavItemActive('/alerts', '/alerts')).toBe(true);
        expect(isNavItemActive('/alerts', '/watchlist')).toBe(false);
        expect(isNavItemActive('/watchlist', '/alerts')).toBe(false);
    });
});
