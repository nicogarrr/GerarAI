/**
 * Barra inferior móvil: 5 destinos que existen en la app y montada en el layout.
 * Ejecución: node --experimental-strip-types --test scripts/bottom-nav-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';

const constants = readFileSync('lib/constants.ts', 'utf8');
const block = constants.slice(constants.indexOf('export const MOBILE_TAB_ITEMS'));
const tabBlock = block.slice(0, block.indexOf('];'));
const hrefs = [...tabBlock.matchAll(/href: '([^']+)'/g)].map((m) => m[1]);

describe('barra inferior móvil', () => {
    it('tiene entre 4 y 5 destinos sin repetir', () => {
        assert.ok(hrefs.length >= 4 && hrefs.length <= 5, String(hrefs.length));
        assert.equal(new Set(hrefs).size, hrefs.length);
    });
    it('orden del recorrido: inicio, explorar, analizar, seguir, cartera', () => {
        assert.deepEqual(hrefs, ['/inicio', '/discover', '/research', '/watchlist', '/portfolio']);
    });
    it('cada destino es una página real', () => {
        for (const href of hrefs) {
            assert.ok(existsSync(`app/(root)${href}/page.tsx`), href);
        }
    });
    it('el layout autenticado la monta y deja hueco bajo el contenido', () => {
        const layout = readFileSync('app/(root)/layout.tsx', 'utf8');
        assert.match(layout, /<BottomNav \/>/);
        // Contrato nuevo (#1805): la barra es UNA fila (min-h-14) + safe-area;
        // los 7.5rem eran de cuando el Cerebro iba apilado encima pisándola.
        assert.ok(layout.includes("pb-[var(--bottom-nav-clearance)]"));
    });
    it('solo se ve en móvil (md:hidden)', () => {
        assert.match(readFileSync('components/layout/BottomNav.tsx', 'utf8'), /md:hidden/);
    });
    it('no es una caja negra: superficie y borde visibles sobre el fondo', () => {
        const nav = readFileSync('components/layout/BottomNav.tsx', 'utf8');
        // gray-950 (#050506) es mas oscuro que el fondo de la app (#0a0a0b):
        // con borde gray-800 la barra parecia una caja negra vacia.
        assert.ok(!nav.includes('bg-gray-950'));
        assert.ok(nav.includes('bg-surface-1'));
        assert.ok(nav.includes('border-theme-separator/60'));
    });
    it('activo inconfundible e inactivo legible, como el Sidebar', () => {
        const nav = readFileSync('components/layout/BottomNav.tsx', 'utf8');
        assert.ok(nav.includes('bg-nav-active/10'));
        assert.ok(nav.includes('text-accent-ink'));
        assert.ok(nav.includes('aria-current'));
        assert.ok(nav.includes('text-foreground'));
        assert.ok(!nav.includes('text-gray-500'));
    });
    it('safe-area en los tres lados y alto del token compartido', () => {
        const nav = readFileSync('components/layout/BottomNav.tsx', 'utf8');
        assert.ok(nav.includes('pb-[env(safe-area-inset-bottom)]'));
        assert.ok(nav.includes('pl-[env(safe-area-inset-left)]'));
        assert.ok(nav.includes('pr-[env(safe-area-inset-right)]'));
        assert.ok(nav.includes('h-[var(--bottom-nav-h)]'));
    });
});
