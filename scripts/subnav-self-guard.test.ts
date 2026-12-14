/** El menú lateral y el cajón comparten destinos. Una barra superior global
 *  repetiría los mismos enlaces o taparía las pestañas propias de la página. */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

// @ts-expect-error TS5097: extensión explícita para node --experimental-strip-types.
import { flattenNavItems, isNavItemActive, NAV_SECTIONS } from '../lib/constants.ts';

const menu = flattenNavItems(NAV_SECTIONS);
const catalog = flattenNavItems();

test('una sola entrada activa al navegar por cartera y sus vistas', () => {
    const portfolio = menu.find((item) => item.href === '/portfolio');
    assert.ok(portfolio?.children?.length);
    for (const { href } of [portfolio, ...portfolio.children]) {
        const active = menu.filter((item) => isNavItemActive(href, item.href));
        assert.deepEqual(active.map((item) => item.href), [href]);
    }
    assert.doesNotMatch(readFileSync('app/(root)/layout.tsx', 'utf8'), /<SectionNav\b/);
});

test('la cartera mantiene su Resumen, Research su entrada y Biblioteca su acceso contextual', () => {
    assert.equal(catalog.find((item) => item.href === '/portfolio')?.labelKey, 'nav.items.resumen');
    assert.equal(menu.find((item) => item.href === '/portfolio')?.labelKey, 'nav.portfolio');
    assert.equal(menu.filter((item) => item.href === '/research').length, 1);
    assert.ok(menu.some((item) => item.href === '/knowledge'));
    assert.equal(catalog.find((item) => item.href === '/knowledge')?.hub, '/research');
    assert.match(readFileSync('components/knowledge/KnowledgeHubTabs.tsx', 'utf8'), /href: '\/knowledge'/);
});

test('el botón controla un cajón móvil accesible con desplazamiento propio', () => {
    const trigger = readFileSync('components/MobileNav.tsx', 'utf8');
    const drawer = readFileSync('components/MobileNavDrawer.tsx', 'utf8');
    assert.match(trigger, /aria-controls="mobile-nav-drawer"/);
    assert.match(trigger, /aria-expanded=\{open\}/);
    assert.match(drawer, /<dialog\b[^>]*id="mobile-nav-drawer"/);
    assert.match(drawer, /overflow-y-auto overscroll-contain/);
    assert.match(drawer, /<NavItems\b/);
});

test('la pista del componente es parametrizable sin romper el texto de tablas', () => {
    const region = readFileSync('components/ui/overflow-scroll-region.tsx', 'utf8');
    assert.match(region, /hint\?: string/, 'prop hint opcional');
    assert.ok(region.includes("hint ?? t('ui.scrollRegion.hintColumns')"), 'default traducido intacto para tablas');
    assert.match(region, /\{resolvedHint\}/);
    for (const [locale, expected] of [['es', 'Desliza para ver más columnas'], ['en', 'Scroll to see more columns']]) {
        assert.equal(JSON.parse(readFileSync(`lib/i18n/messages/${locale}/ui.json`, 'utf8')).scrollRegion.hintColumns, expected);
    }
});

test('Alertas vive bajo el hub Cartera y en la campana, sin copia', () => {
    const primary = NAV_SECTIONS.flatMap((section) => section.items);
    assert.equal(primary.filter((item) => item.href === '/alerts').length, 0);
    assert.ok(primary.find((item) => item.href === '/portfolio')?.children?.some((item) => item.href === '/alerts'));
    assert.equal(menu.filter((item) => item.href === '/alerts').length, 1);
    assert.equal(catalog.find((item) => item.href === '/alerts')?.hub, '/portfolio');
    assert.match(readFileSync('components/layout/HeaderAlertsLink.tsx', 'utf8'), /href="\/alerts" aria-current=\{current \? 'page' : undefined\}/);
});
