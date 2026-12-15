import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
// Los textos de Pro Picks viven en el diccionario es (i18n): se comprueban junto al código.
const ES_PROPICKS_JSON = readFileSync('lib/i18n/messages/es/propicks.json', 'utf8');

test('ProPicks mobile tablist: una fila con scroll e indicio, sin cortar palabras', () => {
    // Patron unico 8397: el scroll vive en ui/tabs con indicio visible y
    // pestana activa a la vista; ProPicks no envuelve ni corta a media palabra.
    const source = (readFileSync('components/proPicks/ProPicksTabs.tsx', 'utf8') + ES_PROPICKS_JSON);
    const list = source.match(/<TabsList[\s\S]*?<\/TabsList>/)?.[0];
    assert.ok(list);
    for (const token of ['min-w-0', 'whitespace-nowrap', 'snap-start']) assert.ok(list.includes(token), token);
    assert.ok(!list.includes('flex-wrap'), 'sin wrap: una sola fila');
    const tabs = readFileSync('components/ui/tabs.tsx', 'utf8');
    assert.ok(tabs.includes('overflow-x-auto') && tabs.includes('scroll-affordance-x'), 'scroll con indicio en el primitivo (pantallas anchas)');
    // En móvil la tira envuelve sin scroll horizontal (globals.css).
    const css = readFileSync('app/globals.css', 'utf8');
    assert.ok(css.includes('[data-slot="tabs-list"]') && css.includes('flex-wrap: wrap'), 'móvil: pestañas envueltas, todas visibles');
    assert.ok(source.includes("['paper', 'propicks.tabs.paper']"), 'paper es subvista de Backtest');
    assert.ok(ES_PROPICKS_JSON.includes('"paper": "Resultados simulados de la IA"'));
});
