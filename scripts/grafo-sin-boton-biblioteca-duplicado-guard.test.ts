/**
 * Duplicado cazado en ux-r18 (sin sesión, código pantalla a pantalla):
 * /knowledge-graph pintaba KnowledgeHubTabs (primera pestaña: Biblioteca
 * -> /knowledge) y, justo debajo, un botón de cabecera «Biblioteca» con
 * el mismo href y la misma etiqueta. Dos controles idénticos en la misma
 * pantalla; la pestaña es la navegación del hub y se queda, el botón sale.
 * Ejecución: node --experimental-strip-types --test scripts/grafo-sin-boton-biblioteca-duplicado-guard.test.ts
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

void test('el grafo no repite el destino Biblioteca de su barra de hub', () => {
    const page = readFileSync('app/(root)/knowledge-graph/page.tsx', 'utf8');
    assert.match(page, /<KnowledgeHubTabs \/>/);
    assert.doesNotMatch(page, /href="\/knowledge"/);
    const tabs = readFileSync('components/knowledge/KnowledgeHubTabs.tsx', 'utf8');
    assert.match(tabs, /href: '\/knowledge'/);
});
