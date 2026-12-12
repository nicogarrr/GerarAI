/**
 * Guard de la decisión A19 sobre el Grafo (/knowledge-graph):
 * - NO enlazado en menú principal ni en pestañas de Biblioteca hasta
 *   reverificarlo con sesión en producción (rompía en A12, ref 1174495047);
 * - la ruta y la página siguen existiendo (URL directa para diagnosticar);
 * - tiene límite de error propio con salida a Biblioteca;
 * - la página enlaza a Biblioteca (acceso de vuelta del hub).
 * Ejecutar: node --experimental-strip-types --test scripts/grafo-decision-a19-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';

const src = (path: string) => readFileSync(path, 'utf8');

describe('Grafo: decisión A19 (sin enlace hasta verificar con sesión)', () => {
  it('no está en las pestañas de Biblioteca ni en el menú', () => {
    const tabs = src('components/knowledge/KnowledgeHubTabs.tsx');
    assert.ok(!tabs.includes("href: '/knowledge-graph'"), 'KnowledgeHubTabs no enlaza el Grafo todavía');
    const constants = src('lib/constants.ts');
    assert.ok(!constants.includes("href: '/knowledge-graph'"), 'el catálogo/menú no enlaza el Grafo todavía');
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
    assert.ok(src('app/(root)/knowledge-graph/page.tsx').includes('href="/knowledge"'));
  });
});
