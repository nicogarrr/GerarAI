/**
 * Pestañas móviles sin solape visual (Cartera 8 / Mercados 5): el indicio
 * de «queda más» es un gutter sólido, no un degradado sobre el texto de la
 * pestaña cortada; en Cartera el icono no roba ancho en móvil y la barra
 * inferior declara la etiqueta completa cuando se trunca.
 * Ejecución: node --experimental-strip-types --test scripts/pestanas-movil-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

describe('pestañas móviles sin solape', () => {
    it('TabsList: gutter sólido con borde, sin degradado sobre el texto', () => {
        const tabs = readFileSync('components/ui/tabs.tsx', 'utf8');
        assert.doesNotMatch(tabs, /bg-gradient-to-l from-surface-1/);
        // Forma vigente: el indicio de «queda más» es la affordance CSS de
        // scroll sobre la lista; ya no hay gutter absoluto con borde.
        assert.match(tabs, /scroll-affordance-x/);
        assert.match(tabs, /overflow-x-auto/);
    });

    it('Cartera: 8 pestañas sin icono en móvil (menos scroll, sin truncar)', () => {
        const cartera = readFileSync('components/portfolio/PortfolioTabs.tsx', 'utf8');
        assert.equal((cartera.match(/hidden h-4 w-4 sm:block/g) ?? []).length, 8);
        assert.doesNotMatch(cartera, /TabsTrigger[^>]*truncate/);
    });

    it('barra inferior: etiqueta completa accesible aunque se trunque', () => {
        const nav = readFileSync('components/layout/BottomNav.tsx', 'utf8');
        // Forma vigente: la etiqueta completa va en aria-label (en táctil no
        // hay hover para un title) y el texto visible no se parte.
        assert.match(nav, /aria-label=\{t\(plainLabelKey\(item\.labelKey, mode\)\)\}/);
        assert.match(nav, /max-w-full whitespace-nowrap/);
    });
});
