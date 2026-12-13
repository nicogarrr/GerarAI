/**
 * /research/sources retirada (Nico, 2026-12-13: innecesaria): duplicaba el
 * inventario e importación de documentos que ya viven en la pestaña
 * Fuentes de cada ficha. Este guard fija que no vuelve ni la vista ni sus
 * enlaces de menú/buscador, que el enlace viejo redirige a /research y
 * que Canales (retirada el mismo día) no reaparece en el catálogo.
 * Ejecución: node --experimental-strip-types --test scripts/research-sin-sources-guard.test.ts
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const read = (path: string) => readFileSync(path, 'utf8');

void test('la ruta heredada no renderiza otro inventario ni formularios', () => {
    const page = read('app/(root)/research/sources/page.tsx');
    assert.match(page, /redirect\('/);
    assert.doesNotMatch(page, /return\s*[(<]|MutationForm|getResearchSources|TickerSearchInput/);
});

void test('la configuración no intercepta marcadores antes de resolver su ticker', () => {
    assert.ok(!read('next.config.ts').includes("source: '/research/sources'"));
});

void test('ningún menú, catálogo ni estado vacío enlaza a la ruta retirada', () => {
    for (const path of [
        'lib/constants.ts',
        'components/research/NewsEventsFlow.tsx',
        'app/(root)/research/[ticker]/page.tsx',
        'components/knowledge/KnowledgeHubTabs.tsx',
    ]) {
        assert.doesNotMatch(read(path), /\/research\/sources/, path);
    }
    assert.doesNotMatch(read('lib/constants.ts'), /\/inversores\/canales/);
});
