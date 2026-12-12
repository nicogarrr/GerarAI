/**
 * Sistema de diseno (2026-12-12, orden de Nicolas: fuera el texto pequeno
 * que no sirve). Suelo de lectura 13 px: `text-xs` ya no es microcopy.
 * Construido sobre #8398 (fuera 11 px / slate-500), no lo rehace: este
 * guard fija los tokens y que los componentes del sistema no vuelvan a
 * etiquetas en versalitas pequenas sin funcion.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

const ROOT = join(__dirname, '..', '..', '..');
const src = (path: string) => readFileSync(join(ROOT, path), 'utf8');

const UI_FILES = [
    'components/ui/badge.tsx',
    'components/ui/button.tsx',
    'components/ui/card.tsx',
    'components/ui/page-header.tsx',
    'components/ui/panel.tsx',
    'components/ui/stat.tsx',
    'components/ui/table.tsx',
];

describe('escala tipografica legible', () => {
    it('globals fija el suelo: xs 13px, sm 14px, base 16px con aire', () => {
        const css = src('app/globals.css');
        expect(css).toContain('--text-xs: 0.8125rem;');
        expect(css).toContain('--text-xs--line-height: 1.125rem;');
        expect(css).toContain('--text-sm: 0.875rem;');
        expect(css).toContain('--text-base: 1rem;');
        expect(css).toContain('--text-base--line-height: 1.625rem;');
        // Espaciado semantico de tarjeta/panel/seccion.
        expect(css).toContain('--spacing-card: 1.25rem;');
        expect(css).toContain('--spacing-panel: 1.5rem;');
    });

    it.each(UI_FILES)('%s: sin texto bajo el suelo ni microcopy en versalitas', (path) => {
        const s = src(path);
        expect(s).not.toContain('text-xs');
        expect(s).not.toMatch(/text-\[(?:[0-9]|1[01])px\]/);
        expect(s).not.toMatch(/uppercase[^"']*tracking-/);
    });

    it('la cifra manda: Stat md a text-3xl y etiqueta legible sin versalitas', () => {
        const s = src('components/ui/stat.tsx');
        expect(s).toContain("md: 'text-3xl font-semibold'");
        expect(s).toContain('text-sm font-medium text-gray-400');
    });

    it('pie publico (legal/contacto) a text-sm, no microcopy', () => {
        expect(src('app/globals.css')).toContain(
            'py-6 text-sm leading-6 text-gray-400',
        );
    });
});
