import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const src = (p: string) => readFileSync(p, 'utf8');

// A21 móvil/flujos: con viewport-fit=cover la app dibuja bajo el notch/isla.
// El shell público ya sumaba los insets laterales; el autenticado solo sumaba
// el superior (header) y el inferior (BottomNav). En horizontal, contenido,
// cabecera, cajón y sidebar quedaban bajo el notch, el panel del Cerebro
// nacía sobre la cabecera (top-20 < safe-top + 56 px) y un diálogo alto
// (p. ej. «silenciar alerta», sin max-h propio) se salía de la pantalla.
describe('shell móvil: safe-areas laterales, teclado y diálogos acotados', () => {
    it('el viewport pide que el teclado redimensione el contenido', () => {
        expect(src('app/layout.tsx')).toContain("interactiveWidget: 'resizes-content'");
        expect(src('app/layout.tsx')).toContain("viewportFit: 'cover'");
    });

    it('contenido, barra inferior, cajón y sidebar suman el inset lateral', () => {
        expect(src('app/(root)/layout.tsx')).toContain('pl-[calc(1rem+env(safe-area-inset-left))]');
        expect(src('app/(root)/layout.tsx')).toContain('pr-[calc(1rem+env(safe-area-inset-right))]');
        expect(src('components/layout/BottomNav.tsx')).toContain('pl-[env(safe-area-inset-left)]');
        const drawer = src('components/MobileNavDrawer.tsx');
        expect(drawer).toContain('pt-[env(safe-area-inset-top)]');
        expect(drawer).toContain('pl-[env(safe-area-inset-left)]');
        expect(drawer).toContain('pb-[env(safe-area-inset-bottom)]');
        const sidebar = src('components/layout/Sidebar.tsx');
        expect(sidebar).toContain('pl-[env(safe-area-inset-left)]');
        // El botón de plegar medía 36x36: objetivo táctil completo.
        expect(sidebar).toContain('min-h-11 min-w-11');
    });

    it('la cabecera suma el inset a su padding en los tres anchos', () => {
        const css = src('app/globals.css');
        expect(css).toContain('padding-left: calc(1rem + env(safe-area-inset-left, 0px))');
        expect(css).toContain('padding-left: calc(1.5rem + env(safe-area-inset-left, 0px))');
        expect(css).toContain('padding-left: calc(2rem + env(safe-area-inset-left, 0px))');
        // La paleta nace bajo la isla/notch, no debajo de él.
        expect(css).toContain('top-[calc(8dvh+env(safe-area-inset-top,0px))]');
    });

    it('ningún diálogo se sale de la pantalla por alto', () => {
        const dialog = src('components/ui/dialog.tsx');
        expect(dialog).toContain('max-h-[calc(100dvh-2rem-env(safe-area-inset-top)-env(safe-area-inset-bottom))]');
        expect(dialog).toContain('overflow-y-auto');
    });

    it('el panel del Cerebro móvil nace bajo la cabecera real', () => {
        for (const file of ['components/brain/GlobalBrain.tsx', 'components/brain/GlobalBrainPanel.tsx']) {
            const panel = src(file);
            expect(panel, file).toContain('top-[calc(var(--shell-top)+0.5rem)]');
            expect(panel, file).not.toContain('bottom-[calc(7rem+env(safe-area-inset-bottom))] top-20');
        }
    });
});
