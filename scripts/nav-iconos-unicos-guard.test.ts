/**
 * Iconos de navegación únicos (ux-r18). Principio A15: destinos vecinos no
 * comparten icono — con el menú lateral colapsado los hijos son solo icono,
 * y Gauge (Exposiciones/Cuellos), CalendarDays (Calendario/Macro),
 * LineChart (Estrés/Screener) y FlaskConical (What-If/Estrategias) se
 * repetían; además Inteligencia y Track record cambiaban de icono entre
 * el menú (NAV_SECTIONS) y el catálogo (ROUTE_CATALOG: buscador/Descubrir).
 * Este guard fija: dentro de cada lista ningún icono se repite y el mismo
 * href lleva el mismo icono en todas las listas.
 * Ejecución: node --experimental-strip-types --test scripts/nav-iconos-unicos-guard.test.ts
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const src = readFileSync('lib/constants.ts', 'utf8');

function listItems(name: string): Array<[string, string]> {
    const start = src.indexOf(`export const ${name}`);
    assert.notEqual(start, -1, name);
    const next = src.indexOf('\nexport const', start + 10);
    const segment = src.slice(start, next === -1 ? undefined : next);
    return [...segment.matchAll(/href: '([^']+)'[^}]*?icon: (\w+)/g)]
        .map((m) => [m[1], m[2]] as [string, string]);
}

void test('ningún icono se repite dentro de una lista de navegación', () => {
    for (const name of ['NAV_SECTIONS', 'ROUTE_CATALOG', 'MOBILE_TAB_ITEMS']) {
        const items = listItems(name);
        assert.ok(items.length > 0, name);
        const icons = items.map(([, icon]) => icon);
        assert.equal(new Set(icons).size, icons.length, `${name}: icono repetido`);
        const hrefs = items.map(([href]) => href);
        assert.equal(new Set(hrefs).size, hrefs.length, `${name}: href repetido`);
    }
});

void test('el mismo destino lleva el mismo icono en menú, catálogo y barra móvil', () => {
    const byHref = new Map<string, string>();
    for (const name of ['NAV_SECTIONS', 'ROUTE_CATALOG', 'MOBILE_TAB_ITEMS']) {
        for (const [href, icon] of listItems(name)) {
            const seen = byHref.get(href);
            assert.ok(seen === undefined || seen === icon, `${href}: ${seen} vs ${icon}`);
            byHref.set(href, icon);
        }
    }
});
