import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const tabs = readFileSync('components/portfolio/PortfolioTabs.tsx', 'utf8');

test('F280: el header de /portfolio apila título y acciones hasta lg', () => {
    // A 768px (md) la fila sm:flex-row repartía el ancho entre el bloque del
    // título (min-w-0) y los 4 controles, y «Mi Cartera» se partía en dos
    // líneas. Hasta lg el header va en columna: título completo y acciones
    // debajo a todo el ancho.
    assert.match(tabs, /flex flex-col gap-4 mb-6 lg:flex-row lg:items-center lg:justify-between/);
    assert.doesNotMatch(tabs, /gap-4 mb-6 sm:flex-row/);
});

const summary = readFileSync('components/portfolio/PortfolioSummary.tsx', 'utf8');

test('F328: los importes del resumen se escalan a 360px en vez de recortarse', () => {
    // Diseno 2026-12-12: a 360px la rejilla es de 1 columna (P23), la tarjeta
    // mide ~328px y el neto cabe a text-3xl; las demas cifras a text-xl.
    // En 2 columnas (>=420px, tarjeta >=190px) text-xl/2xl no recorta.
    assert.match(summary, /text-3xl sm:text-4xl font-bold/);
    const escalados = summary.match(/text-xl sm:text-2xl font-bold/g) ?? [];
    assert.equal(escalados.length, 3);
    assert.doesNotMatch(summary, /text-base min-\[420px\]:text-lg/);
});

const addBtn = readFileSync('components/portfolio/AddTransactionButton.tsx', 'utf8');
const allocation = readFileSync('components/portfolio/PortfolioAllocation.tsx', 'utf8');

test('F336: «Añadir inversión» envuelve su texto a 360px en vez de recortarse', () => {
    // La celda grid-cols-2 a 360px dejaba el botón con clientWidth 140 <
    // scrollWidth 147 (texto nowrap recortado). <sm envuelve; sm+ intacto.
    assert.match(addBtn, /whitespace-normal[\s\S]*?sm:whitespace-nowrap/);
    assert.match(addBtn, /min-h-\[44px\]/);
});

test('F337: las barras de distribución no reservan ancho de donut ni del antiguo botón flotante', () => {
    assert.match(allocation, /id="portfolio-allocation-legend" className="w-full space-y-1\.5"/);
    assert.match(allocation, /min-w-0 flex-1 overflow-hidden/);
    // Adjacent class order is not the contract. The visible percentage must
    // stay together and out of the rail's flex shrink. Geometry is exercised
    // on the rendered component in e2e/portfolio-allocation-width.spec.tsx.
    const percentageClasses = /<span className="([^"]+)"[^>]*>\s*\{f\.formatPercent\(item\.percentage/.exec(allocation)?.[1];
    assert.ok(percentageClasses, 'percentage column is present');
    const tokens = new Set(percentageClasses.split(/\s+/));
    for (const token of ['shrink-0', 'whitespace-nowrap', 'text-right', 'tabular-nums']) {
        assert.ok(tokens.has(token), `percentage column preserves ${token}`);
    }
    assert.doesNotMatch(allocation, /PortfolioAllocationChart|md:pr-24|h-\[250px\]/);
});
