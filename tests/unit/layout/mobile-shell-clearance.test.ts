import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

// Guardia móvil (frente 6, 14-dic-2026): tres regresiones vistas en pantalla
// estrecha. Son guardias de fuente, como vista-tabs-mobile.test.ts: jsdom no
// hace layout, así que se fija el contrato de clases/CSS que evita el fallo.
const source = (path: string) => readFileSync(path, 'utf8');

describe('cabecera del Cerebro en móvil', () => {
    const panel = source('components/brain/GlobalBrainPanel.tsx');

    it('la cabecera envuelve en vez de recortar las acciones', () => {
        // Con flex-nowrap, icono+título+«Ticker»+pastilla+3 acciones de 44 px
        // superaban los 390 px y el botón de cerrar salía fuera del panel.
        const header = panel.match(/<CardHeader className="([^"]+)"/);
        expect(header, 'CardHeader del panel encontrado').toBeTruthy();
        expect(header![1]).toContain('flex-wrap');
        expect(panel).not.toContain('flex-1 flex-nowrap items-center');
    });

    it('la pastilla de página puede encoger y bajar de línea', () => {
        const pill = panel.match(/data-testid="brain-page-context"[\s\S]{0,400}?className="([^"]+)"/);
        expect(pill, 'pastilla de página encontrada').toBeTruthy();
        expect(pill![1]).toContain('min-w-0');
        expect(pill![1]).toContain('max-w-full');
        expect(pill![1]).not.toContain('shrink-0');
    });
});

describe('screener sin buscadores apilados en móvil', () => {
    it('sin caja CTA duplicada a «Mis filtros» antes del primer dato', () => {
        const page = source('app/(root)/screener/page.tsx');
        expect(page).not.toContain('screener.fullMarketCta');
        // El destino sigue alcanzable: pestaña «Mis filtros» y tarjeta del motor.
        expect(page).toContain('/screener?tab=filtros');
    });

    it('presets y catálogo envuelven en móvil, sin scroll horizontal', () => {
        // Retest móvil 19-dic (Explorar 6,5): la fila desplazable de filtros
        // escondía chips fuera de pantalla; ahora envuelven como las
        // pestañas de vistas del screener.
        const workspace = source('components/screeners/ScreenersWorkspace.tsx');
        const rows = workspace.match(/className="mt-3 flex flex-wrap gap-2"/g);
        expect(rows).toHaveLength(2);
        expect(workspace).not.toContain('flex-nowrap gap-2 overflow-x-auto');
    });
});

describe('barra inferior sin tapar contenido', () => {
    it('un solo token de alto/hueco para barra, layout y scroll', () => {
        const css = source('app/globals.css');
        expect(css).toContain('--bottom-nav-h: 3.5rem');
        expect(css).toContain('--bottom-nav-clearance: calc(var(--bottom-nav-h) + 1rem');
        expect(css).toContain('scroll-padding-bottom: var(--bottom-nav-clearance)');
        expect(source('app/(root)/layout.tsx')).toContain('pb-[var(--bottom-nav-clearance)]');
        expect(source('components/layout/BottomNav.tsx')).toContain('h-[var(--bottom-nav-h)]');
    });

    it('la bandeja del comparador reserva su hueco sobre la barra', () => {
        const tray = source('components/search/CompareTray.tsx');
        expect(tray).toContain('data-compare-tray');
        expect(tray).toContain('bottom-[calc(var(--bottom-nav-h)+0.75rem');
        const css = source('app/globals.css');
        expect(css).toContain('html:has([data-compare-tray])');
        expect(css).toContain('--compare-tray-clearance: calc(var(--compare-tray-h, 0px) + 0.75rem)');
        expect(css).toContain('var(--compare-tray-clearance, 0px)');
        expect(tray).toContain('new ResizeObserver(syncHeight)');
        expect(tray).toContain("rootStyle.removeProperty('--compare-tray-h')");
        expect(source('app/(root)/layout.tsx')).toContain('app-content');
    });
});
