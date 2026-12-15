import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

const read = (path: string) => readFileSync(new URL(`../${path}`, import.meta.url), 'utf8');

test('Alertas: enlaces de tarjeta con objetivo tactil de 44 px', () => {
    const src = read('components/alerts/AlertsManager.tsx') + read('components/alerts/TriggeredAlertEvidence.tsx');
    assert.doesNotMatch(src, /className="text-xs text-teal-400 hover:text-teal-300 hover:underline"/);
    // Forma vigente: texto text-sm con padding; el objetivo táctil se mantiene.
    assert.match(src, /inline-flex min-h-\[44px\] items-center px-2 py-2 text-sm/);
});

test('Cartera: tickers de la distribucion con objetivo tactil de 44 px', () => {
    const src = read('components/portfolio/PortfolioAllocation.tsx');
    // Forma vigente: alto 44px (min-h-11) y ancho w-16; mismo objetivo táctil.
    assert.match(src, /inline-flex min-h-11 w-16 shrink-0 items-center text-sm font-medium text-gray-200 truncate/);
});
