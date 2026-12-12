import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const src = (p: string) => readFileSync(p, 'utf8');

// A22 UX móvil + a11y: A21 cerró el puntero grueso y los insets <md, pero
// quedaban tres huecos de la misma clase:
// 1) el contenido autenticado perdía el inset lateral a >=md (md:px-6 /
//    lg:px-8 pisaban el pl/pr con safe-area): en horizontal/tablet el borde
//    derecho quedaba bajo el notch;
// 2) el objetivo táctil solo fijaba el alto: iconos de 36 px de ancho,
//    enlaces de acción inline-flex con sm:min-h-0 y labels de checkbox sin
//    min-h-11 seguían por debajo de 44 px con el dedo;
// 3) panel del Cerebro (md y maximizado), tour y diálogos no descontaban
//    los insets, y el skip-link del shell autenticado nacía bajo la isla.
describe('A22 shell: safe-areas a cualquier ancho y objetivos 44x44', () => {
    it('el contenido suma el inset también en md y lg', () => {
        const layout = src('app/(root)/layout.tsx');
        expect(layout).toContain('md:pl-[calc(1.5rem+env(safe-area-inset-left))]');
        expect(layout).toContain('md:pr-[calc(1.5rem+env(safe-area-inset-right))]');
        expect(layout).toContain('lg:pl-[calc(2rem+env(safe-area-inset-left))]');
        expect(layout).toContain('lg:pr-[calc(2rem+env(safe-area-inset-right))]');
        expect(layout).not.toContain('md:px-6');
        expect(layout).not.toContain('lg:px-8');
    });

    it('puntero grueso: ancho 44, enlaces de acción y labels de casilla', () => {
        const css = src('app/globals.css');
        const start = css.indexOf('Puntero grueso = dedo');
        const block = css.slice(start, css.indexOf('/* Market News Component Styles */', start));
        expect(block).toContain('min-width: 44px');
        expect(block).toContain('[role="switch"]');
        expect(block).toContain('[role="checkbox"]');
        expect(block).toContain('a[class*="inline-flex"]');
        expect(block).toContain('label:has(> input[type="checkbox"]:not(.sr-only))');
    });

    it('Cerebro, tour, diálogo y skip-link descuentan los insets', () => {
        expect(src('components/brain/GlobalBrainPanel.tsx')).toContain('md:pr-[env(safe-area-inset-right)]');
        expect(src('components/brain/GlobalBrainPanel.tsx')).toContain('top-[calc(1rem+env(safe-area-inset-top))]');
        expect(src('components/brain/GlobalBrain.tsx')).toContain('md:pr-[env(safe-area-inset-right)]');
        expect(src('components/GuidedTour.tsx')).toContain('md:right-[calc(1.5rem+env(safe-area-inset-right))]');
        expect(src('components/ui/dialog.tsx')).toContain(
            'max-w-[calc(100%-2rem-env(safe-area-inset-left)-env(safe-area-inset-right))]',
        );
        expect(src('app/globals.css')).toContain(
            'top: calc(env(safe-area-inset-top, 0px) + 0.75rem);',
        );
    });
});
