/**
 * Guard de la decisión sobre el Grafo (/knowledge-graph):
 * - A19: sin enlace hasta reverificarlo con sesión (rompía en A12).
 * - A22 (#8266): re-enlazado SOLO en las pestañas del hub de Biblioteca
 *   (el recorrido con navegador real lo marcó «grafo sin entrada visible»);
 *   sigue fuera del menú principal/catálogo.
 * - tiene límite de error propio con salida a Biblioteca;
 * - la página enlaza a Biblioteca (acceso de vuelta del hub).
 * Ejecutar: node --experimental-strip-types --test scripts/grafo-decision-a19-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';

const src = (path: string) => readFileSync(path, 'utf8');

describe('Grafo: decisión A19/A22 (entrada solo en el hub de Biblioteca)', () => {
  it('está en las pestañas de Biblioteca y no en el menú', () => {
    const tabs = src('components/knowledge/KnowledgeHubTabs.tsx');
    assert.equal((tabs.match(/href: '\/knowledge-graph'/g) ?? []).length, 1, 'KnowledgeHubTabs enlaza el Grafo una vez (#8266)');
    const constants = src('lib/constants.ts');
    assert.ok(!constants.includes("href: '/knowledge-graph'"), 'el catálogo/menú no enlaza el Grafo');
  });

  it('la ruta sigue existiendo por URL directa', () => {
    assert.ok(existsSync('app/(root)/knowledge-graph/page.tsx'));
  });

  it('tiene límite de error propio con salida a Biblioteca', () => {
    const boundary = src('app/(root)/knowledge-graph/error.tsx');
    assert.match(boundary, /RouteErrorView/);
    assert.match(boundary, /fallback=\{\{ href: '\/knowledge'/);
  });

  it('la página enlaza de vuelta a Biblioteca', () => {
    // Forma vigente: la vuelta a Biblioteca son las pestañas del hub.
    assert.ok(src('app/(root)/knowledge-graph/page.tsx').includes('<KnowledgeHubTabs />'));
  });
});
