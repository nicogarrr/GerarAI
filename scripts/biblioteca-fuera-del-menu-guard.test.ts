/**
 * Biblioteca (/knowledge) fuera del menú principal (decisión delegada de
 * Nicolás, 2026-12-12): es un hub de moderación/conocimiento, no un destino
 * diario. Lo que NO cambia y este guard fija:
 *  - la ruta y la página siguen existiendo (deep-links intactos);
 *  - sigue en ROUTE_CATALOG con su hub (migas, buscador y subnav);
 *  - se llega desde el Cerebro, la búsqueda y el grafo.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
// @ts-expect-error TS5097: extensión explícita para node --experimental-strip-types.
import { flattenNavItems, NAV_SECTIONS, sectionForRoute } from '../lib/constants.ts';
// @ts-expect-error TS5097: extensión explícita para node --experimental-strip-types.
import { buildCrumbs } from '../lib/nav/build-crumbs.ts';

const source = (path: string) => readFileSync(path, 'utf8');

void test('Biblioteca no es hub: cuelga de Investigación en el acordeón', () => {
  const menuHrefs = NAV_SECTIONS.flatMap((section) => section.items.map((item) => item.href));
  assert.ok(!menuHrefs.includes('/knowledge'), '/knowledge no debe estar en NAV_SECTIONS');
  assert.equal(menuHrefs.length, 7, 'el menú principal son los siete hubs en acordeón');
  const allHrefs = flattenNavItems(NAV_SECTIONS).map((item) => item.href);
  assert.ok(allHrefs.includes('/alerts'), '/alerts sigue en el menú, como hijo de Cartera');
  assert.ok(allHrefs.includes('/knowledge'), '/knowledge vuelve al menú como hija de Investigación (2026-12-14)');
});

void test('la ruta /knowledge sigue existiendo y catalogada con su hub', () => {
  assert.ok(existsSync('app/(root)/knowledge/page.tsx'), 'la página de Biblioteca no se borra');
  const item = flattenNavItems().find((node) => node.href === '/knowledge');
  assert.ok(item, '/knowledge debe seguir en ROUTE_CATALOG (migas, buscador, subnav)');
  assert.equal(item?.hub, '/research');
  assert.equal(item?.labelKey, 'nav.items.knowledge');
  assert.equal(sectionForRoute('/knowledge'), '/research');
});

void test('deep-links y migas de Biblioteca intactos', () => {
  assert.deepEqual(
    buildCrumbs('/knowledge').map((crumb) => [crumb.href, crumb.labelKey]),
    [
      ['/inicio', 'nav.items.inicio'],
      ['/knowledge', 'nav.items.knowledge'],
    ],
  );
});

void test('acceso desde la búsqueda: catálogo en la paleta y botón en /search', () => {
  const dialog = source('components/SearchCommandDialog.tsx');
  assert.ok(dialog.includes('ROUTE_CATALOG'), 'la paleta de búsqueda lee el catálogo (con /knowledge)');
  assert.ok(
    source('app/(root)/search/page.tsx').includes('href="/knowledge"'),
    '/search enlaza a Biblioteca',
  );
});

void test('acceso desde el Cerebro: enlace en el panel y citas a documentos', () => {
  assert.ok(
    source('components/brain/GlobalBrainPanel.tsx').includes('href="/knowledge"'),
    'la cabecera del Cerebro enlaza a Biblioteca',
  );
  assert.ok(
    source('components/brain/BrainLibraryAnswer.tsx').includes('/knowledge?document='),
    'las citas del Cerebro siguen abriendo el documento en Biblioteca',
  );
});

void test('acceso desde el grafo: /knowledge-graph enlaza a Biblioteca', () => {
  assert.ok(
    source('app/(root)/knowledge-graph/page.tsx').includes('<KnowledgeHubTabs')
      && source('components/knowledge/KnowledgeHubTabs.tsx').includes("href: '/knowledge'"),
    'el grafo enlaza a Biblioteca',
  );
});
