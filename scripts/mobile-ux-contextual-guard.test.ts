/**
 * Contrato UX móvil: barra de 5 destinos, menú contextual de la ficha,
 * regiones de tabla y gráficos sin saltos ni gestos encadenados.
 * Ejecución: node --experimental-strip-types --test scripts/mobile-ux-contextual-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const read = (path: string) => readFileSync(path, 'utf8');

describe('UX móvil: 5 destinos, menú contextual, tablas y gráficos', () => {
    it('la barra inferior tiene exactamente 5 destinos en 5 columnas', () => {
        const constants = read('lib/constants.ts');
        const block = constants.slice(constants.indexOf('export const MOBILE_TAB_ITEMS'));
        const tabBlock = block.slice(0, block.indexOf('];'));
        const hrefs = [...tabBlock.matchAll(/href: '([^']+)'/g)].map((m) => m[1]);
        assert.equal(hrefs.length, 5, hrefs.join(','));
        assert.equal(new Set(hrefs).size, 5);
        assert.match(read('components/layout/BottomNav.tsx'), /grid-cols-5/);
    });

    it('el menú contextual de la ficha no se pega a los bordes ni encadena el scroll', () => {
        const menu = read('components/research/CompanyActionsMenu.tsx');
        assert.match(menu, /collisionPadding=\{12\}/);
        assert.match(menu, /overscroll-contain/);
        assert.match(menu, /min-h-\[44px\]/);
        assert.match(menu, /focus-visible:outline-teal-400/);
        assert.match(menu, /w-\[min\(92vw,15rem\)\]/);
    });

    it('la región de tabla contiene el gesto horizontal y muestra el foco', () => {
        const table = read('components/ui/table.tsx');
        assert.match(table, /overflow-x-auto overscroll-x-contain/);
        assert.match(table, /focus-visible:outline-teal-400/);
        assert.match(table, /tabular-nums/);
    });

    it('carga y error del gráfico técnico miden lo mismo que el lienzo', () => {
        const chart = read('components/research/CompanyTechnicalChart.tsx');
        const canvas = chart.match(/h-\[(\d+)px\] w-full rounded-lg[^"]*?sm:h-\[(\d+)px\]/);
        assert.ok(canvas, 'lienzo del gráfico');
        for (const role of ['status', 'alert']) {
            // Forma vigente: las cajas ganaron variante xl.
            const box = chart.match(new RegExp(`grid h-\\[(\\d+)px\\][^"]*?sm:h-\\[(\\d+)px\\][^"]*" role="${role}"`));
            assert.ok(box, `caja ${role}`);
            assert.deepEqual([box[1], box[2]], [canvas[1], canvas[2]], role);
        }
    });

    it('el eje de fechas del NAV no amontona etiquetas en pantallas estrechas', () => {
        assert.match(read('components/portfolio/PortfolioNavChart.tsx'), /minTickGap=\{28\}/);
    });
});
