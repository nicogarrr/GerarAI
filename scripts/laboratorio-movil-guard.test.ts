/**
 * Laboratorio/Estrés/What-If en móvil (360-390 px): la tarjeta
 * introductoria compartía fila con el enlace de nivel (`flex-1` junto a
 * un `shrink-0`), así que quedaba en una columna estrecha de media
 * pantalla con el texto en columna y la otra mitad vacía. La intro va
 * ahora a ancho completo y el enlace debajo; desde `sm` vuelve la fila.
 * Sin scroll horizontal de página (las tablas anchas quedan contenidas
 * en su propio `overflow-x-auto`) y objetivos táctiles >= 44 px
 * (`min-h-11`/`min-w-11`).
 * Ejecución: node --experimental-strip-types --test scripts/laboratorio-movil-guard.test.ts
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const read = (path: string) => readFileSync(path, 'utf8');

void test('la intro de Laboratorio y Estrés ocupa todo el ancho en móvil', () => {
    for (const page of [
        'app/(root)/portfolio/laboratorio/page.tsx',
        'app/(root)/portfolio/stress/page.tsx',
    ]) {
        const source = read(page);
        assert.match(source, /flex flex-col items-stretch gap-3 sm:flex-row sm:flex-wrap sm:items-start/, page);
        assert.match(source, /w-full min-w-0 max-w-3xl flex-1/, page);
        assert.doesNotMatch(source, /mt-3 flex flex-wrap items-start gap-3/, page);
        assert.match(source, /<main[^>]*w-full min-w-0 max-w-\[1600px\]/, page);
    }
    const experience = read('components/ui/experience-mode.tsx');
    assert.match(experience, /w-full min-w-0 break-words rounded-xl border border-gray-800 bg-surface-1 p-4/);
    assert.match(experience, /inline-flex min-h-11 min-w-11 shrink-0 items-center/);
});

void test('What-If y Laboratorio no desbordan en horizontal a 360-390 px', () => {
    const whatIfPage = read('app/(root)/portfolio/what-if/page.tsx');
    assert.match(whatIfPage, /<main[^>]*w-full min-w-0 max-w-\[1600px\]/);

    const simulator = read('components/portfolio/WhatIfSimulator.tsx');
    assert.match(simulator, /max-w-full overflow-x-auto \[overscroll-behavior-x:contain\]/);
    assert.match(simulator, /min-w-0 p-4 sm:p-6/);

    const scenario = read('components/portfolio/WhatIfScenarioPanel.tsx');
    assert.match(scenario, /max-w-full overflow-x-auto \[overscroll-behavior-x:contain\]/);
    assert.match(scenario, /min-w-0 p-4 sm:p-6/);

    const laboratorio = read('components/portfolio/LaboratorioP13.tsx');
    assert.match(laboratorio, /flex w-full min-w-0 flex-col/);
    assert.match(laboratorio, /overflow-x-auto px-4 \[overscroll-behavior-x:contain\]/);
    assert.match(laboratorio, /grid min-w-0 gap-4 text-sm text-gray-300 md:grid-cols-3/);
    // Controles del diario/simulador: etiqueta flexible e input a ancho completo.
    assert.match(laboratorio, /flex min-w-0 flex-1 basis-32 flex-col gap-1/);
    assert.doesNotMatch(laboratorio, /min-h-11 w-(24|28|32) max-w-full/);
});

void test('tarjetas del hub y estrés: una columna, sin fila con scroll, táctil >= 44 px', () => {
    const hub = read('components/layout/HubChildren.tsx');
    assert.match(hub, /grid min-w-0 grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3/);
    assert.doesNotMatch(hub, /overflow-x-auto/);
    assert.match(hub, /inline-flex min-h-11 min-w-11 max-w-full items-center/);
    assert.match(hub, /min-h-11 w-full min-w-0 flex-col/);

    const stress = read('components/historical-stress/HistoricalStressView.tsx');
    assert.match(stress, /grid min-w-0 gap-3 md:grid-cols-2 xl:grid-cols-3/);
    assert.doesNotMatch(stress, /whitespace-nowrap/);
    assert.match(stress, /min-h-11 min-w-11 rounded border/);
});
