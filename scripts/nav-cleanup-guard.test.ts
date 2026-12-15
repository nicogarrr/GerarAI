/**
 * Quick win UX 3: nav limpio. Sin duplicados Plan/Mi plan ni Ayuda x2, sin
 * /research/workflows en el árbol principal y «Vista de mercado» renombrada
 * a «Mercado».
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
// @ts-expect-error TS5097: extensión explícita para node --experimental-strip-types.
import { flattenNavItems, NAV_SECTIONS, ROUTE_CATALOG, showsNavSectionTitle } from '../lib/constants.ts';

const constants = readFileSync('lib/constants.ts', 'utf8');
const sidebar = readFileSync('components/layout/Sidebar.tsx', 'utf8');
const navEs = JSON.parse(readFileSync('lib/i18n/messages/es/nav.json', 'utf8'));
const breadcrumbs = readFileSync('components/layout/Breadcrumbs.tsx', 'utf8');

test('cada destino del sidebar aparece una sola vez (árbol + pie)', () => {
    const menu = flattenNavItems(NAV_SECTIONS).map((item) => item.href);
    const footer = [...sidebar.matchAll(/<IntentLink\b[^>]*href="([^"]+)"/g)].map((match) => match[1]);
    const destinations = [...menu, ...footer];
    assert.equal(new Set(destinations).size, destinations.length, 'destino duplicado en el menú o pie');
    assert.deepEqual(footer, ['/help']);
    for (const href of ['/plan', '/screener', '/insider']) assert.ok(menu.includes(href), href);
    for (const href of ['/security', '/settings', '/export']) {
        assert.ok(!destinations.includes(href), href);
    }
    const dropdown = readFileSync('components/UserDropdownMenu.tsx', 'utf8');
    for (const href of ['/security', '/settings', '/export']) {
        assert.ok(dropdown.includes(`<IntentLink href="${href}"`), href);
    }
});

test('la sección del plan tiene un solo destino: sin título duplicado', () => {
    assert.equal(navEs.sections.miPlan, 'Mi plan');
    const section = ROUTE_CATALOG.find((section) => section.titleKey === 'nav.sections.miPlan');
    assert.ok(section, 'sección Mi plan no encontrada');
    assert.deepEqual(section.items.map((item) => item.href), ['/plan']);
    assert.equal(showsNavSectionTitle(section), false);
});

test('/research/workflows eliminado (pagina sin uso)', () => {
    assert.ok(!constants.includes('/research/workflows'), 'Workflows no debe estar en la navegacion');
    assert.ok(!breadcrumbs.includes("'workflows'"));
});

test('«Vista de mercado» pasa a «Mercado»', () => {
    assert.equal(navEs.screener, 'Explorar acciones');
    assert.ok(!constants.includes('Vista de mercado'), 'queda el nombre antiguo');
    assert.match(constants, /href: '\/screener',\s*labelKey: 'nav.screener',\s*icon: LineChart,\s*hub: '\/discover',/);
});

test('el árbol del sidebar encoge con min-h-0: el pie queda alcanzable', () => {
    // Sin min-h-0 en un flex-col, el nav no encoge por debajo de su
    // contenido: el aside supera h-dvh y el pie (Ayuda) cae bajo el
    // fold sin scroll interno en viewports bajos.
    const sidebar = readFileSync('components/layout/Sidebar.tsx', 'utf8');
    assert.match(sidebar, /min-h-0 flex-1 overflow-y-auto/);
});

test('el alto del aside descuenta la zona pegajosa (h-dvh a secas destierra el pie)', () => {
    // Con h-dvh y top-0 el aside mide el viewport entero empezando debajo
    // del header a scroll 0: sus ultimos --shell-top px caen bajo el fold.
    // El alto correcto es 100dvh - --shell-top anclado a top: --shell-top.
    assert.match(sidebar, /top-\[var\(--shell-top\)\]/);
    assert.match(sidebar, /h-\[calc\(100dvh-var\(--shell-top\)\)\]/);
});

/**
 * Coherencia real de navegación (auditoría 17-oct): antes este guard pasaba
 * mientras /temas, /cuellos, /macro-calendar, /portfolio/stress y
 * /research/assistant no estaban en NINGUNA lista (sin miga legible, sin
 * buscador) y /alerts y /export no resaltaban ninguna sección. Estas pruebas
 * cruzan el filesystem con el ROUTE_CATALOG para que una ruta nueva sin
 * catalogar (o una entrada del catálogo sin página) rompa CI.
 */
import { existsSync, readdirSync, statSync } from 'node:fs';
import { join } from 'node:path';

const catalog = flattenNavItems();
const catalogHrefs = catalog.map((item) => item.href);

function listRoutes(dir: string, base: string): string[] {
    const routes: string[] = [];
    if (existsSync(join(dir, 'page.tsx'))) routes.push(base || '/');
    for (const entry of readdirSync(dir)) {
        const full = join(dir, entry);
        if (statSync(full).isDirectory()) routes.push(...listRoutes(full, `${base}/${entry}`));
    }
    return routes;
}

// Rutas reales fuera del catálogo A PROPÓSITO. Cada una lleva su motivo; una
// ruta nueva que no esté en el catálogo ni aquí rompe el guard.
const CATALOG_EXCEPTIONS: Record<string, string> = {
    // /export, /settings y /security ya están en el catálogo (auditoría de
    // flujo): sin hub, para migas y buscador, sin entrada en el menú lateral.
    // '/research/data-health' se eliminó entera por decisión de Nico (2026-10-20).
    // /search entró en el catálogo (2026-12-14): enlazada desde Biblioteca,
    // ficha y watchlist, fuera del catálogo dejaba la barra inferior sin
    // activo y las migas en solo «Inicio». Cuelga de Investigación.
    // /inversores/mas-compradas y /inversores/solape ya no existen: son
    // vistas de /ownership (decision de Nico, WhatsApp 2026-10-20 00:59).
    '/inversores/conceptos': 'se accede desde Aprender; las migas y el menú conservan ese contexto',
    '/research/sources': 'redirect de compatibilidad a la ficha (Datos y fuentes) o al índice de empresas',
    '/politicos': 'redirect de compatibilidad a /insider#politicos (la lista es una sección de Insiders; Nico 2026-11-08: sin pestañas nuevas)',
    // El asistente de research se unificó en el Cerebro: la ruta queda solo
    // como redirect que lo abre (handoff sessionStorage + evento open-brain).
    '/calendar/resultados': 'pestaña de CalendarTabs (subnav propio de Calendarios)',
    '/calendar/dividendos': 'pestaña de CalendarTabs (subnav propio de Calendarios)',
    '/calendar/ipos': 'pestaña de CalendarTabs (subnav propio de Calendarios)',
    '/calendar/suscripcion': 'pestaña de CalendarTabs (subnav propio de Calendarios)',
    '/research/assistant': 'redirect de compatibilidad al Cerebro (asistente unificado)',
    // app/(root)/portfolio/riesgo/page.tsx:12 — redirect('/risk'); la ruta
    // queda como URL estable del hub de riesgo y un redirect no se cataloga.
    '/portfolio/riesgo': 'redirect de compatibilidad al hub de riesgo /risk (mismo patrón que /research/assistant)',
    // 2026-12-10, evidencia verificada en código (investigación aprobada por main):
    // /recomendaciones salió de aquí al entrar en el catálogo (W5):
    // ya tiene migas, buscador y subnav de Research.
    '/screener/fosos': 'pestaña de ScreenerTabs (subnav propio del screener), components/screener/ScreenerTabs.tsx:13',
    '/research/moat-ranking': 'redirect permanente de compatibilidad a /screener/fosos (A18: Fosos vive en el Screener)',
    '/screener/backtest': 'pestaña Backtest de /screener (ScreenerTabs.tsx:14, key backtest)',
    '/taxes/cosecha': 'pestaña Cosecha de /taxes (TaxesView.tsx:571); la URL aislada existe para recalcular por parámetro force (TaxHarvestView.tsx:110)',
    // Subpáginas reales de Ajustes (#7773): las cubre SettingsNav y las migas
    // propias de la sección; /settings#hash antiguos redirigen aquí
    // (SettingsLegacyHashRedirect). No son hubs del menú lateral.
    '/settings/conexiones': 'subpágina de Ajustes (SettingsNav); aloja IBKR, Telegram y canales de entrega',
    '/settings/dca-alertas': 'subpágina de Ajustes (SettingsNav); aloja los avisos por niveles (DCA)',
    '/settings/fiscalidad': 'subpágina de Ajustes (SettingsNav); aloja el declarante fiscal',
    '/settings/ia': 'subpágina de Ajustes (SettingsNav); aloja LLM y cuota',
    '/settings/perfil': 'subpágina de Ajustes (SettingsNav); aloja idioma, usuario y divisa',
    '/screeners': 'redirect de compatibilidad a /screener?tab=filtros (A13-F2b, un solo destino)',
    '/settings/dca': 'redirect de compatibilidad a /settings/dca-alertas (la URL adivinada no cae en 404)',
    '/knowledge-graph': 'fuera del catalogo/menu a proposito; re-enlazado solo en el hub de Biblioteca en A22 (#8266), ver KnowledgeHubTabs; hub/migas/barra inferior por el subtree de Biblioteca en NAV_SECTIONS',
    '/deals': 'tras el flag PUBLIC_DEALS_ENABLED (apagado por defecto, la pagina declara seccion no activada): catalogarla la anunciaria en buscador/migas antes de activarla; catalogar al encender el flag',
};

const HUBS = new Set(['/inicio', '/portfolio', '/research', '/discover', '/watchlist', '/knowledge', '/alerts', '/mercados', '/propicks/estrategias', '/comunidad']);

test('toda ruta estática de app/(root) está en el ROUTE_CATALOG o excepción documentada', () => {
    const routes = listRoutes('app/(root)', '')
        .filter((route) => !route.includes('[')) // dinámicas: las cubre el ancla por prefijo
        .filter((route) => route !== '/');
    for (const route of Object.keys(CATALOG_EXCEPTIONS)) {
        assert.ok(routes.includes(route), 'excepción sin ruta: ' + route);
        assert.ok(!catalogHrefs.includes(route), 'excepción ya catalogada: ' + route);
    }
    const missing = routes.filter((route) => !catalogHrefs.includes(route) && !(route in CATALOG_EXCEPTIONS));
    assert.deepEqual(missing, [], `rutas sin catalogar ni excepción: ${missing.join(', ')}`);
});

test('todo href del ROUTE_CATALOG existe como página (root o pública)', () => {
    const missing = catalogHrefs.filter((href) => {
        const path = href.split('?')[0]; // pestañas del buscador: /portfolio?tab=movimientos
        return !existsSync(join('app/(root)', path, 'page.tsx')) &&
            !existsSync(join('app/(public)', path, 'page.tsx'));
    });
    assert.deepEqual(missing, [], `entradas del catálogo sin página: ${missing.join(', ')}`);
});

test('ningún href se repite en el ROUTE_CATALOG', () => {
    const seen = new Set<string>();
    const dupes = catalogHrefs.filter((href) => (seen.has(href) ? true : (seen.add(href), false)));
    assert.deepEqual(dupes, []);
});

test('cada item del catálogo declara un hub conocido o null', () => {
    for (const item of catalog) {
        assert.ok(item.hub === null || (item.hub !== undefined && HUBS.has(item.hub)), item.href);
    }
});

test('sectionForRoute se deriva del catálogo: sin listas de rutas paralelas', () => {
    const fn = constants.slice(
        constants.indexOf('export function sectionForRoute'),
        constants.indexOf('export function showsNavSectionTitle'),
    );
    assert.match(fn, /flattenNavItems\(\)/);
    assert.ok(!fn.includes("'/"), 'sectionForRoute no debe listar rutas a mano');
});

test('lateral y cajón comparten el árbol completo, sin segunda barra ni destinos huérfanos', () => {
    for (const nav of [sidebar, readFileSync('components/NavItems.tsx', 'utf8')]) {
        assert.match(nav, /NAV_SECTIONS\.map\(/);
        assert.match(nav, /item\.children\.map\(/);
        assert.match(nav, /aria-current=\{ariaCurrent\(childActive,/);
    }
    assert.doesNotMatch(readFileSync('app/(root)/layout.tsx', 'utf8'), /<(SectionNav|HubNav)\b/);
    const menu = flattenNavItems(NAV_SECTIONS).map((item) => item.href);
    assert.deepEqual(menu.filter((href) => !catalogHrefs.includes(href)), []);
    for (const href of ['/inversores', '/ownership', '/insider', '/inversores/aprender',
        '/calendar', '/corporate-actions', '/macro-calendar']) {
        assert.equal(menu.filter((target) => target === href).length, 1, href);
    }
});

test('/discover se deriva del catálogo: sin lista de tarjetas paralela', () => {
    const page = readFileSync('app/(root)/discover/page.tsx', 'utf8');
    assert.match(page, /HubChildren/);
    assert.ok(!page.includes("href:'/"), 'sin tools hardcodeados en /discover');
    const hubChildren = readFileSync('components/layout/HubChildren.tsx', 'utf8');
    assert.match(hubChildren, /NAV_SECTIONS/, 'las tarjetas salen del árbol del menú, sin lista paralela');
});
