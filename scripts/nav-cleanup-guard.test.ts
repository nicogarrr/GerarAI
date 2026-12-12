/**
 * Quick win UX 3: nav limpio. Sin duplicados Plan/Mi plan ni Ayuda x2, sin
 * /research/workflows en el árbol principal y «Vista de mercado» renombrada
 * a «Mercado».
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const constants = readFileSync('lib/constants.ts', 'utf8');
const sidebar = readFileSync('components/layout/Sidebar.tsx', 'utf8');
const navEs = JSON.parse(readFileSync('lib/i18n/messages/es/nav.json', 'utf8'));
const breadcrumbs = readFileSync('components/layout/Breadcrumbs.tsx', 'utf8');

test('cada destino del sidebar aparece una sola vez (árbol + pie)', () => {
    // /plan y /help tenían entrada en NAV_SECTIONS Y en el pie del sidebar.
    assert.ok(!sidebar.includes('FooterLink href="/plan"'), '/plan duplicado en el pie del sidebar');
    assert.ok(!sidebar.includes('FooterLink href="/help"'), '/help duplicado en el pie del sidebar');
    // /security no está en el árbol: su pie se mantiene.
    assert.ok(!sidebar.includes('FooterLink href="/security"'));
    // #7523: el menu del avatar se carga diferido en UserDropdownMenu.tsx.
    assert.ok(readFileSync("components/UserDropdownMenu.tsx", "utf8").includes('router.push("/security")'));
    // /export, /settings y /security entran en el catálogo (migas y buscador),
    // pero no en NAV_SECTIONS, que es lo que pinta el sidebar.
    const sidebarTree = constants.slice(constants.indexOf('export const NAV_SECTIONS'), constants.indexOf('export const ROUTE_CATALOG'));
    assert.ok(!sidebarTree.includes("href: '/export'"), '/export no debe entrar en el menú lateral');
    // En el árbol completo (NAV_SECTIONS + ROUTE_CATALOG), cada href una vez,
    // salvo los destinos que viven en el menú lateral Y en el catálogo (como
    // /recomendaciones desde #7766): /plan, /screener e /insider entraron en
    // NAV_SECTIONS en A12-vivo para dejar de ser rutas huérfanas y siguen en
    // ROUTE_CATALOG para migas, buscador y subnav.
    const tree = constants.slice(constants.indexOf('export const NAV_SECTIONS'), constants.indexOf('export function flattenNavItems'));
    for (const href of ['/help']) {
        const occurrences = tree.split(`href: '${href}'`).length - 1;
        assert.equal(occurrences, 1, `${href} debe aparecer exactamente una vez en el árbol`);
    }
    for (const href of ['/plan', '/screener', '/insider']) {
        assert.ok(sidebarTree.includes(`href: '${href}'`), `${href} debe entrar en el menú lateral (A12-vivo, rutas huérfanas)`);
    }
});

test('la sección del plan tiene un solo destino: sin título duplicado', () => {
    assert.equal(navEs.sections.miPlan, 'Mi plan');
    // «Mi plan» con un solo item no muestra título (showsNavSectionTitle) y
    // el nav deja de leer «Mi plan / Plan» seguidos.
    const section = /titleKey: 'nav.sections.miPlan',\s*\n\s*items: \[([\s\S]*?)\],\s*\n\s*\}/.exec(constants);
    assert.ok(section, 'sección Mi plan no encontrada');
    assert.equal((section[1].match(/href:/g) ?? []).length, 1);
    assert.match(constants, /export function showsNavSectionTitle[\s\S]*?section\.items\.length > 1/);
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
    // contenido: el aside supera h-dvh y el pie (Seguridad) cae bajo el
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

const catalogBlock = constants.slice(
    constants.indexOf('export const ROUTE_CATALOG'),
    constants.indexOf('export const MOBILE_TAB_ITEMS'),
);
const catalogHrefs = [...catalogBlock.matchAll(/href: '([^']+)'/g)].map((m) => m[1]);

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
    '/search': 'página-herramienta del buscador global, se abre desde el header',
    // /inversores/mas-compradas y /inversores/solape ya no existen: son
    // vistas de /ownership (decision de Nico, WhatsApp 2026-10-20 00:59).
    // Subpáginas del módulo Inversores: las cubre su HubNav propio
    // (app/(root)/inversores/layout.tsx) y las migas las nombran vía
    // SUBROUTE_LABELS/humanizeSlug.
    '/inversores/aprender': 'subnav propio de Inversores (HubNav); índice de Aprender (Opción A, decisión de Nico 2026-10-20)',
    '/inversores/cartas': 'subnav propio de Inversores (HubNav)',
    '/inversores/videos': 'subnav propio de Inversores (HubNav)',
    '/inversores/conceptos': 'subnav propio de Inversores (HubNav)',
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
    '/knowledge-graph': 'fuera del catalogo/menu a proposito; re-enlazado solo en el hub de Biblioteca en A22 (#8266), ver KnowledgeHubTabs',
    '/deals': 'tras el flag PUBLIC_DEALS_ENABLED (apagado por defecto, la pagina declara seccion no activada): catalogarla la anunciaria en buscador/migas antes de activarla; catalogar al encender el flag',
};

const HUBS = new Set(['/inicio', '/portfolio', '/research', '/discover', '/watchlist', '/knowledge', '/alerts']); // /alerts es su propio hub (subnavHide: sin subnav, seccion propia)

test('toda ruta estática de app/(root) está en el ROUTE_CATALOG o excepción documentada', () => {
    const routes = listRoutes('app/(root)', '')
        .filter((route) => !route.includes('[')) // dinámicas: las cubre el ancla por prefijo
        .filter((route) => route !== '/');
    const catalog = new Set(catalogHrefs);
    const missing = routes.filter((route) => !catalog.has(route) && !(route in CATALOG_EXCEPTIONS));
    assert.deepEqual(missing, [], `rutas sin catalogar ni excepción: ${missing.join(', ')}`);
});

test('todo href del ROUTE_CATALOG existe como página (root o pública)', () => {
    const missing = catalogHrefs.filter(
        (href) =>
            !existsSync(join('app/(root)', href, 'page.tsx')) &&
            !existsSync(join('app/(public)', href, 'page.tsx')),
    );
    assert.deepEqual(missing, [], `entradas del catálogo sin página: ${missing.join(', ')}`);
});

test('ningún href se repite en el ROUTE_CATALOG', () => {
    const seen = new Set<string>();
    const dupes = catalogHrefs.filter((href) => (seen.has(href) ? true : (seen.add(href), false)));
    assert.deepEqual(dupes, []);
});

test('cada item del catálogo declara su hub y es uno de los 6 hubs o null', () => {
    const itemCount = (catalogBlock.match(/href: '/g) ?? []).length;
    const hubDecls = [...catalogBlock.matchAll(/hub: (null|'[^']+')/g)].map((m) => m[1]);
    assert.equal(hubDecls.length, itemCount, 'cada item declara hub exactamente una vez');
    for (const hub of hubDecls) {
        if (hub === 'null') continue;
        assert.ok(HUBS.has(hub.replaceAll("'", '')), `hub desconocido: ${hub}`);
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

test('SectionNav se deriva del catálogo y cede en el hub fusionado Inversores/Señales', () => {
    const nav = readFileSync('components/layout/SectionNav.tsx', 'utf8');
    assert.match(nav, /flattenNavItems/);
    // Decision de Nico (WhatsApp 2026-10-20 00:59): /inversores, /insider y
    // /ownership comparten el HubNav del hub fusionado (4 pestañas), asi que
    // SectionNav se excluye ahi por ruta. Revierte la mitad de #1924 (doble
    // barra): una sola barra, la del hub. /inversores/canales sigue fuera
    // porque pertenece al hub Biblioteca.
    const literals = [...nav.matchAll(/'(\/[^']*)'/g)].map((m) => m[1]).filter((l) => l.startsWith('/'));
    // Calendarios (/calendar, /macro-calendar, /corporate-actions) tambien se
    // excluyen: CalendarTabs es su unica barra, con «Cartera» de primera pestaña
    // (opcion B, WhatsApp 2026-10-28 08:46).
    assert.deepEqual([...new Set(literals)].sort(), [
        '/calendar',
        '/corporate-actions',
        '/discover',
        '/insider',
        '/insider/',
        '/inversores',
        '/inversores/',
        '/inversores/canales',
        '/macro-calendar',
        '/ownership',
        '/ownership/',
    ]);
    // El HubNav compartido SI incluye 13F e Insiders: es la barra del hub fusionado.
    const hub = readFileSync('app/(root)/inversores/_components/HubNav.tsx', 'utf8');
    assert.ok(hub.includes('"/ownership"') && hub.includes('"/insider"'));
    assert.ok(!hub.includes('lime-'));
});

test('/discover se deriva del catálogo: sin lista de tarjetas paralela', () => {
    const page = readFileSync('app/(root)/discover/page.tsx', 'utf8');
    assert.match(page, /flattenNavItems/);
    assert.ok(!page.includes("href:'/"), 'sin tools hardcodeados en /discover');
});
