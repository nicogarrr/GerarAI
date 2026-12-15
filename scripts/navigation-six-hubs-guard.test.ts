import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
// @ts-expect-error TS5097: extensión explícita para node --experimental-strip-types.
import { flattenNavItems, isNavHubActive, MOBILE_TAB_ITEMS, navHubForPathname, NAV_SECTIONS, ROUTE_CATALOG } from '../lib/constants.ts';
const source=(p:string)=>readFileSync(p,'utf8');

// Nombre histórico del fichero (seis hubs); hoy son siete. El guard anterior
// seguía exigiendo las tres secciones planas de antes y estaba en rojo en
// main: se actualiza al árbol real en vez de borrar la cobertura.
test('siete hubs de primer nivel en acordeón, sin destinos planos ni duplicados',()=>{
 assert.equal(NAV_SECTIONS.length, 1);
 assert.equal(NAV_SECTIONS[0].titleKey, undefined);
 const hubs = NAV_SECTIONS[0].items;
 assert.deepEqual(hubs.map((item) => item.href), [
  '/inicio', '/portfolio', '/discover', '/mercados', '/research',
  '/propicks/estrategias', '/comunidad',
 ]);
 // Hijos por hub: el acordeón despliega solo el hub abierto, así que a la
 // vista hay 7 hubs (+ hijos del abierto), nunca los 36 destinos planos.
 assert.deepEqual(hubs.map((item) => (item.children ?? []).length), [0, 9, 7, 4, 4, 2, 3]);
 const menu = flattenNavItems(NAV_SECTIONS).map((item) => item.href);
 assert.equal(menu.length, 36);
 assert.equal(new Set(menu).size, menu.length);
 assert.ok(hubs.find((item) => item.href === '/research')?.children?.some((item) => item.href === '/knowledge'), 'Biblioteca cuelga de Investigación');
 // Cuenta demo fuera del lateral (duplicaba el menú del avatar); sigue en
 // el catálogo para migas/buscador y alcanzable desde el avatar.
 assert.ok(!menu.includes('/paper-trading'), 'la demo no vive en el lateral');
 assert.ok(flattenNavItems(ROUTE_CATALOG).some((item) => item.href === '/paper-trading'));
 assert.ok(source('components/UserDropdownMenu.tsx').includes('"/paper-trading"'));
 // La campana vive en HeaderAlertsLink (label desde Header).
 assert.ok(source('components/Header.tsx').includes("<HeaderAlertsLink label={t('shell.header.alerts')} />"));
 assert.equal(JSON.parse(source('lib/i18n/messages/es/shell.json')).header.alerts,'Alertas');
 const layout = source('app/(root)/layout.tsx');
 assert.match(layout, /<Sidebar\b/);
 assert.match(layout, /<BottomNav\b/);
 assert.match(source('components/Header.tsx'), /<MobileNav\b/);
 assert.doesNotMatch(layout, /<SectionNav\b/);
 assert.ok(!source('components/layout/Sidebar.tsx').includes('FooterLink href="/security"'));
});

test('acordeón lateral y cajón: un hub abierto, chevron accesible, colapsado sin hijos',()=>{
 for (const src of [source('components/layout/Sidebar.tsx'), source('components/NavItems.tsx')]) {
  assert.match(src, /navHubForPathname\(pathname, search\)/, 'el hub abierto se deriva de la ruta');
  assert.match(src, /aria-expanded=\{open\}/);
  assert.match(src, /aria-controls=\{childrenId\}/);
  assert.match(src, /\{open && item\.children && \(/, 'los hijos solo se pintan con el hub abierto');
  assert.match(src, /shell\.nav\.(expandHub|collapseHub)/);
 }
 const sidebar = source('components/layout/Sidebar.tsx');
 // En modo colapsado (iconos) no hay hijos ni chevron: solo los 7 hubs.
 assert.match(sidebar, /open=\{!collapsed && openHub === item\.href\}/);
 assert.match(sidebar, /\{!collapsed && item\.children && \(/);
 // Un solo buscador: la lupa/botón de la cabecera. El cajón móvil ya no
 // repite la paleta dentro del drawer.
 assert.doesNotMatch(source('components/MobileNavDrawer.tsx'), /SearchCommand/);
 assert.match(source('components/Header.tsx'), /<SearchCommand/);
});

test('navHubForPathname abre el hub que contiene la ruta',()=>{
 const cases: Record<string, string | null> = {
  '/inicio': '/inicio',
  '/portfolio': '/portfolio',
  '/alerts': '/portfolio',
  '/portfolio/laboratorio': '/portfolio',
  '/paper-trading': '/portfolio',
  '/watchlist': '/discover',
  '/screeners/abc': '/discover',
  '/mercados': '/mercados',
  '/hoy': '/mercados',
  '/resumenes': '/mercados',
  '/macro-calendar': '/mercados',
  '/research/MSFT': '/research',
  '/comparador': '/research',
  '/plan': '/propicks/estrategias',
  '/dca': '/propicks/estrategias',
  '/inversores/cartas': '/comunidad',
  '/inversores/conceptos/x': '/comunidad',
  '/knowledge': '/research',
  '/help': null,
  '/settings': null,
 };
 for (const [path, hub] of Object.entries(cases)) {
  assert.equal(navHubForPathname(path), hub, path);
 }
 // El enlace de DCA redirige a la misma ruta que ProPicks, con otra pestaña.
 assert.equal(navHubForPathname('/propicks'), '/discover');
 assert.equal(navHubForPathname('/propicks', new URLSearchParams('tab=oportunidades')), '/propicks/estrategias');
});

test('barra inferior: su pestaña o ninguna, nunca una falsa (hubs sin pestaña)',()=>{
 const activeTabs = (path: string) =>
  MOBILE_TAB_ITEMS.filter((item) => isNavHubActive(path, item.href)).map((item) => item.href);
 const cases: Record<string, string[]> = {
  '/inicio': ['/inicio'],
  '/discover': ['/discover'],
  '/screener': ['/discover'],
  '/mercados': [],
  '/hoy': [],
  '/resumenes': [],
  '/macro-calendar': [],
  '/cripto': [],
  '/comunidad': [],
  '/inversores/aprender': [],
  '/research': ['/research'],
  '/research/MSFT': ['/research'],
  '/research/news': ['/research'],
  // isNavHubActive documenta Biblioteca/Grafo como destinos propios del lateral.
  // No encender Investigación falsa en la barra inferior.
  '/knowledge': [],
  '/knowledge-graph': [],
  '/watchlist': ['/watchlist'],
  '/portfolio': ['/portfolio'],
  '/portfolio/intelligence': ['/portfolio'],
  '/portfolio/laboratorio': ['/portfolio'],
  // Alertas: campana propia en cabecera; ninguna pestaña (no Cartera).
  '/alerts': [],
  '/alerts/': [],
  '/paper-trading': ['/portfolio'],
  '/propicks/estrategias': [],
  '/plan': [],
  '/dca': [],
  // Apoyo/sistema: ninguna pestaña, a propósito.
  '/help': [],
  '/settings': [],
  '/security': [],
 };
 for (const [path, tabs] of Object.entries(cases)) {
  assert.deepEqual(activeTabs(path), tabs, path);
 }
});
