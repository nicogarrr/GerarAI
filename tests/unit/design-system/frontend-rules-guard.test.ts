/**
 * Reglas de frontend profesional (docs/FRONTEND_DESIGN_RULES.md, adaptadas
 * de Vercel Web Interface Guidelines): las primitivas del sistema no usan
 * `transition-all` (se animan propiedades concretas) y la capa base fija
 * touch-action, tap-highlight, titulares equilibrados y overscroll
 * contenido en overlays.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

const ROOT = join(__dirname, '..', '..', '..');
const src = (path: string) => readFileSync(join(ROOT, path), 'utf8');

const PRIMITIVES = [
    'components/ui/button.tsx',
    'components/ui/input.tsx',
    'components/ui/select.tsx',
    'components/ui/textarea.tsx',
];

describe('reglas de frontend profesional', () => {
    it.each(PRIMITIVES)('%s: sin transition-all', (path) => {
        expect(src(path)).not.toContain('transition-all');
    });

    it('globals: utilidades sin transition-all', () => {
        const css = src('app/globals.css');
        // Solo el comentario de reduced-motion puede nombrarlo.
        const uses = css.match(/transition-all/g) ?? [];
        expect(uses).toHaveLength(1);
        expect(css).toContain('son transition-all/colors/');
    });

    it('globals: controles sin zoom por doble toque ni destello de tap', () => {
        const css = src('app/globals.css');
        expect(css).toContain('touch-action: manipulation;');
        expect(css).toContain('-webkit-tap-highlight-color: transparent;');
    });

    it('globals: titulares equilibrados y overlays con overscroll contenido', () => {
        const css = src('app/globals.css');
        expect(css).toContain('text-wrap: balance;');
        expect(css).toContain('[data-slot="dialog-content"]');
        expect(css).toContain('overscroll-behavior: contain;');
    });
});
