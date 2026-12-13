import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
// @ts-expect-error TS5097: extensión explícita para node --experimental-strip-types.
import { flattenNavItems, NAV_SECTIONS } from '../lib/constants.ts';
const source=(p:string)=>readFileSync(p,'utf8');
test('eleven primary destinations in three sections, contextual tools and a global alerts link',()=>{
 // Los hijos también tienen href, pero no son destinos de primer nivel.
 assert.deepEqual(NAV_SECTIONS.map((section) => section.titleKey), [
  'nav.sections.principal', 'nav.sections.analisis', 'nav.sections.senales',
 ]);
 assert.deepEqual(NAV_SECTIONS.map((section) => section.items.map((item) => item.href)), [
  ['/inicio', '/portfolio', '/plan', '/alerts'],
  ['/research', '/recomendaciones', '/propicks', '/screener'],
  ['/discover', '/insider', '/watchlist'],
 ]);
 const menu = flattenNavItems(NAV_SECTIONS).map((item) => item.href);
 assert.equal(new Set(menu).size, menu.length);
 assert.ok(!menu.includes('/knowledge'), 'Biblioteca se abre desde Cerebro o la búsqueda');
 // La campana vive en HeaderAlertsLink (label desde Header); la aserción
 // anterior buscaba el aria-label inline y estaba en rojo en main.
 assert.ok(source('components/Header.tsx').includes("<HeaderAlertsLink label={t('shell.header.alerts')} />"));
 assert.equal(JSON.parse(source('lib/i18n/messages/es/shell.json')).header.alerts,'Alertas');
 const layout = source('app/(root)/layout.tsx');
 assert.match(layout, /<Sidebar\b/);
 assert.match(layout, /<BottomNav\b/);
 assert.match(source('components/Header.tsx'), /<MobileNav\b/);
 assert.doesNotMatch(layout, /<SectionNav\b/);
 assert.ok(!source('components/layout/Sidebar.tsx').includes('FooterLink href="/security"'));
 // La clave puede ir inline o via i18nPageTitle (#5067); si va via helper, su
 // contrato (getT -> { title: t(key) }) queda fijado aqui: sin el, el helper
 // podria dejar de traducir sin que ninguna guarda lo note.
 const discoverPage=source('app/(root)/discover/page.tsx');
 const metaHelper=source('lib/i18n/metadata.ts');
 const helperTraduce=metaHelper.includes('const t = await getT();')&&metaHelper.includes('return { title: t(titleKey) };');
 const discoverInline=discoverPage.includes("t('discover.metaTitle')");
 const discoverHelper=helperTraduce&&discoverPage.includes("i18nPageTitle('discover.metaTitle')");
 assert.ok((discoverInline||discoverHelper) && source('lib/i18n/messages/es/discover.json').includes('"Descubrir"'));
 assert.ok(JSON.parse(source('lib/i18n/messages/en/discover.json')).metaTitle,'discover.metaTitle debe existir tambien en en');
});
