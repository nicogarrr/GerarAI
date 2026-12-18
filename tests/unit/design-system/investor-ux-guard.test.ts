/**
 * UX de inversor (ronda 2026-12-18): escanear posiciones sin perder contexto.
 * - El nivel de detalle no se duplica en escritorio (cabecera + pantalla);
 *   en móvil sigue en pantalla porque la cabecera lo oculta.
 * - La fila enfocada por teclado y la seleccionada se distinguen sin
 *   depender solo del color de fondo.
 * - La cabecera de tabla queda visible al desplazar regiones con altura
 *   máxima, con fondo opaco.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

const ROOT = join(__dirname, '..', '..', '..');
const src = (path: string) => readFileSync(join(ROOT, path), 'utf8');

describe('UX inversor: contexto y escaneo', () => {
    it('nivel de detalle en pantalla solo en móvil (sin duplicado con cabecera)', () => {
        const exp = src('components/ui/experience-mode.tsx');
        expect(exp).toContain('data-testid="experience-level-link"');
        expect(exp).toContain('min-h-11 sm:hidden');
        expect(exp).toContain('data-testid="header-experience-level"');
    });

    it('fila de tabla: foco dentro y selección visibles sin solo color', () => {
        const table = src('components/ui/table.tsx');
        expect(table).toContain('focus-within:bg-surface-2/60');
        expect(table).toContain('data-[state=selected]:shadow-[inset_3px_0_0_var(--color-nav-active)]');
    });

    it('cabecera de tabla sticky con fondo opaco en regiones con scroll', () => {
        const css = src('app/globals.css');
        expect(css).toContain('[data-slot="table-region"] thead th');
        expect(css).toContain('background-color: var(--color-surface-2);');
    });
});
