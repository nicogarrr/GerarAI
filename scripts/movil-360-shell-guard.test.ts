/**
 * Móvil 360-390 px (frente código, sin verificar en navegador real):
 * la cabecera no empuja la cuenta fuera con letra grande ni tacto
 * cómodo, los desplegables de Watchlist no salen por el borde, la
 * barra inferior reserva su hueco y ningún control que cambia la app
 * (nivel, letra, personalizar) vive fuera de Ajustes.
 * Ejecución: node --experimental-strip-types --test scripts/movil-360-shell-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const css = readFileSync('app/globals.css', 'utf8');
const header = readFileSync('components/Header.tsx', 'utf8');
const drawer = readFileSync('components/MobileNavDrawer.tsx', 'utf8');
const bottomNav = readFileSync('components/layout/BottomNav.tsx', 'utf8');
const layout = readFileSync('app/(root)/layout.tsx', 'utf8');
const watchlist = readFileSync('app/(root)/watchlist/page.tsx', 'utf8');
const columnsPicker = readFileSync('components/watchlist/WatchlistColumnsPicker.tsx', 'utf8');
const discover = readFileSync('app/(root)/discover/page.tsx', 'utf8');

describe('móvil 360-390: cabecera y menú sin desborde', () => {
    it('los seis accesos de cabecera fijan su ancho en px bajo sm', () => {
        // En rem, al 125 % de letra cada acceso mide 55 px y la fila
        // supera 360 px; con tacto cómodo (52 px) pasa igual.
        assert.match(
            css,
            /@media \(max-width: 639\.98px\) \{\s*html \.header-wrapper :is\(button, a\) \{\s*width: 48px;\s*min-width: 48px;/,
        );
        // La regla va tras la de tacto cómodo: si no, su min-width
        // de 52 px gana y la cuenta vuelve a salir de pantalla.
        assert.ok(css.indexOf('.header-wrapper :is(button, a)') > css.indexOf('data-touch="comfortable"'));
    });

    it('el botón del Cerebro del drawer respira como la lista', () => {
        assert.match(drawer, /mx-2 mb-3 mt-2 flex min-h-11 shrink-0/);
        assert.doesNotMatch(drawer, /mb-3 flex min-h-11 w-full/);
    });
});

describe('móvil 360-390: Watchlist y Explorar sin corte lateral', () => {
    it('ordenar y columnas se anclan a la fila entera en móvil', () => {
        assert.match(watchlist, /className="relative flex flex-wrap items-center justify-between/);
        assert.match(watchlist, /<details className="relative max-sm:static xl:hidden">/);
        assert.match(columnsPicker, /<details className="relative max-sm:static" data-testid="watchlist-columns-picker">/);
        for (const source of [watchlist, columnsPicker]) {
            assert.match(source, /max-sm:inset-x-0 max-sm:min-w-0 max-sm:max-w-none/);
        }
        // Ningún desplegable de la fila sin tope de viewport fuera de móvil.
        assert.match(columnsPicker, /min-w-56 max-w-\[calc\(100vw-2rem\)\]/);
    });

    it('Explorar puede encoger y su título parte palabra', () => {
        assert.match(discover, /<main id="content" className="mx-auto w-full min-w-0 max-w-6xl overflow-x-clip/);
        assert.match(discover, /<h1 className="break-words text-4xl/);
    });
});

describe('móvil 360-390: barra inferior y controles solo en Ajustes', () => {
    it('un solo token de alto/hueco para barra, layout y foco', () => {
        assert.match(css, /--bottom-nav-clearance: calc\(var\(--bottom-nav-h\)/);
        assert.match(css, /scroll-padding-bottom: var\(--bottom-nav-clearance\)/);
        assert.match(layout, /pb-\[var\(--bottom-nav-clearance\)\]/);
        assert.match(bottomNav, /h-\[var\(--bottom-nav-h\)\]/);
        // Letra grande: dos filas reservadas también a 390 px.
        assert.match(css, /@media \(max-width: 479px\)[\s\S]*?--bottom-nav-h: 5\.6rem;/);
    });

    it('sin selector de nivel, letra ni personalizar en cabecera, menú o barra', () => {
        for (const source of [header, drawer, bottomNav]) {
            assert.doesNotMatch(source, /ExperienceModeForm|TextSizeForm|HomeCustomizeForm|setExperienceMode/);
        }
    });
});
