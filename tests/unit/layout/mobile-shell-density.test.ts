import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

// Guardia del shell movil (frente A, 2026-12-16): densidad/scroll a
// 360-390 px sin bajar la lectura de 16 px ni los objetivos tactiles.
// jsdom no hace layout: se fija el contrato CSS/clases que lo garantiza,
// como mobile-shell-clearance.test.ts.
const source = (path: string) => readFileSync(path, 'utf8');
const css = source('app/globals.css');

describe('lectura movil a 16 px', () => {
    it('text-sm sube a 1rem y text-xs a 0.875rem solo bajo 640 px', () => {
        const mobile = css.slice(css.indexOf('@media screen and (max-width: 39.99rem)'));
        expect(mobile).toContain('--text-sm: 1rem;');
        expect(mobile).toContain('--text-sm--line-height: 1.5rem;');
        expect(mobile).toContain('--text-xs: 0.875rem;');
        // Las tablas de datos no son prosa: quedan a 14 px para no empujar
        // columnas fuera de pantalla.
        expect(mobile).toContain('table {');
        expect(mobile).toContain('font-size: 0.875rem;');
    });

    it('la etiqueta de la barra inferior fija 13 px y no hereda el text-xs movil', () => {
        const nav = source('components/layout/BottomNav.tsx');
        expect(nav).toContain('whitespace-nowrap text-[0.8125rem]');
        expect(nav).toContain('min-h-14');
    });
});

describe('densidad del shell movil', () => {
    it('un solo token de margen lateral para contenedor, cabecera y contenido', () => {
        expect(css).toContain('--shell-gutter: 1rem;');
        expect(css).toContain('--shell-gutter: 0.75rem;');
        expect(css).toContain('--shell-gutter: 1.5rem;');
        expect(css).toContain('--shell-gutter: 2rem;');
        expect(css).toContain('padding-inline: var(--shell-gutter);');
        expect(source('app/(root)/layout.tsx')).toContain(
            'pl-[calc(var(--shell-gutter)+env(safe-area-inset-left))]',
        );
        expect(source('components/pwa/InstallPromptBanner.tsx')).toContain(
            'ml-[calc(var(--shell-gutter)+env(safe-area-inset-left))]',
        );
    });

    it('Card, Panel y Dialog respiran menos en movil y recuperan en escritorio', () => {
        expect(source('components/ui/card.tsx')).toContain('p-4 sm:space-y-2 sm:p-5 lg:p-6');
        expect(source('components/ui/panel.tsx')).toContain("container: 'p-4 sm:p-5 lg:p-6'");
        expect(source('components/ui/dialog.tsx')).toContain('p-4 shadow-xl duration-200 sm:gap-4 sm:p-6');
    });

    it('celdas de tabla mas estrechas en movil: menos scroll horizontal', () => {
        const table = source('components/ui/table.tsx');
        expect(table).toContain('px-3 py-3 align-middle sm:p-4');
        expect(table).toContain('scroll-affordance-x');
        expect(table).toContain('overflow-x-auto');
    });
});

describe('barra inferior y overlays sin tapar ni desbordar', () => {
    it('el shell publico reserva el token de clearance, no un alto fijo', () => {
        const shell = source('components/layout/PublicShell.tsx');
        expect(shell).toContain('pb-[var(--bottom-nav-clearance)]');
        expect(shell).not.toContain('4.5rem+env(safe-area-inset-bottom)');
    });

    it('popover, menu y select nunca superan el ancho util con safe-area', () => {
        for (const path of [
            'components/ui/popover.tsx',
            'components/ui/dropdown-menu.tsx',
            'components/ui/select.tsx',
        ]) {
            expect(source(path), path).toContain(
                'max-w-[calc(100vw-1.5rem-env(safe-area-inset-left)-env(safe-area-inset-right))]',
            );
        }
    });

    it('la accion principal del dialogo va a todo ancho en movil', () => {
        expect(source('components/ui/dialog.tsx')).toContain('[&>*]:w-full');
        expect(source('components/ui/button.tsx')).toContain('max-sm:whitespace-normal');
    });
});
