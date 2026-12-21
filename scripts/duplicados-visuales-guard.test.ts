/**
 * Guard de duplicados visuales (queja de Nicolás 13-dic-2026, tras #8464):
 * la misma cifra o el mismo aviso no sale dos veces en una pantalla con
 * bases distintas sin rotular.
 * Ejecución: node --experimental-strip-types --test scripts/duplicados-visuales-guard.test.ts
 */
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import test from 'node:test';

const glance = readFileSync('components/research/QuickGlancePanel.tsx', 'utf8');
const esResearch = readFileSync('lib/i18n/messages/es/research.json', 'utf8');
const enResearch = readFileSync('lib/i18n/messages/en/research.json', 'utf8');
const watchlistPage = readFileSync('app/(root)/watchlist/page.tsx', 'utf8');
const esWatchlist = readFileSync('lib/i18n/messages/es/watchlist.json', 'utf8');
const enWatchlist = readFileSync('lib/i18n/messages/en/watchlist.json', 'utf8');
const notice = readFileSync('components/ai/AiAvailabilityNotice.tsx', 'utf8');
const brainPanel = readFileSync('components/brain/GlobalBrainPanel.tsx', 'utf8');

test('el recorrido del Vistazo rotula su precio base (ASTS: dos % sin base)', () => {
    assert.match(glance, /meanUpside', \{ pct: formatPercent\(recorrido[\s\S]*?price: formatPrice\(livePrice, analystTarget\.currency\)/);
    assert.match(esResearch, /"meanUpside": "Recorrido a la media \(media − precio\) \/ precio: \{pct\} vs \{price\}"/);
    assert.match(enResearch, /"meanUpside": "Upside to mean \(mean − price\) \/ price: \{pct\} vs \{price\}"/);
});

test('la procedencia de la watchlist se dice una vez, en la barra, no en el resumen de puesto', () => {
    assert.doesNotMatch(esWatchlist, /"summary": "[^"]*\{source\}/);
    assert.doesNotMatch(enWatchlist, /"summary": "[^"]*\{source\}/);
    assert.doesNotMatch(watchlistPage, /fairValue\.summary', \{ source:/);
    // La nota de la barra sigue llevando la procedencia (tesis/motor).
    // La firma vigente añade `covered` al mismo InfoTip (#9200): se pinea la
    // presencia de la nota con su procedencia, no la lista exacta de argumentos.
    assert.match(watchlistPage, /overview\.sourceNote', \{ labels: breakdown\.labels\.join\(' \/ '\), source: sourceNote/);
});

test('el aviso de disponibilidad de IA idéntico se pinta una sola vez por pantalla', () => {
    assert.match(notice, /useNoticeSlot\(/);
    assert.match(notice, /if \(!noticeVisible\) return null;/);
    // El panel flotante del Cerebro gana sobre el aviso de la página.
    // Valor vigente (#9200): dedupePriority={10}. La semántica de useNoticeSlot
    // es «mayor prioridad gana», así que el Cerebro (10) sigue tapando el
    // aviso de página (0/1); pinea también failFastQuota, que lo acompaña.
    assert.match(brainPanel, /<AiAvailabilityNotice availability=\{availability\} dedupePriority=\{10\} failFastQuota/);
});

test('el aviso del Cerebro no repite su texto dentro de la misma línea (bug 01:49)', () => {
    const esBrain = readFileSync('lib/i18n/messages/es/brain.json', 'utf8');
    const enBrain = readFileSync('lib/i18n/messages/en/brain.json', 'utf8');
    // Degradado en una frase y renovación sin repetir «cuota agotada».
    assert.match(esBrain, /"degraded": "IA limitada: se usará un respaldo y la respuesta puede quedar incompleta\."/);
    assert.match(esBrain, /"resetsAt": "La cuota se renueva el \{date\}\."/);
    assert.match(enBrain, /"degraded": "AI is limited: a backup will be used and the answer may be incomplete\."/);
    assert.match(enBrain, /"resetsAt": "The quota renews on \{date\}\."/);
    // El motivo que ya dice el estado no se concatena otra vez.
    assert.match(notice, /const redundantReason = \(key === 'degraded' && status\?\.reason === 'fallback'\)/);
    assert.match(notice, /\(key === 'off' && status\?\.reason === 'disabled'\)/);
    // Sin ruido de hora de comprobación y renovación en la misma línea.
    assert.doesNotMatch(notice, /aiAvailability\.(checkedAt|checkFailedAt)/);
    // Forma vigente: la renovación cierra el <span> de estado dentro del <p>,
    // tras stateCopy y el motivo no redundante.
    assert.match(notice, /\{renewalCopy \? ` \$\{renewalCopy\}` : null\}<\/span><\/p>/);
});

test('el aviso de filas futuras de Insider sale una sola vez en la pagina', () => {
    const insiderPage = readFileSync('app/(root)/insider/page.tsx', 'utf8');
    const insiderFeed = readFileSync('components/insider/InsiderFeed.tsx', 'utf8');
    const insiderOps = readFileSync('components/insider/InsiderOperationsView.tsx', 'utf8');
    // Una sola linea bajo la cabecera, con el mayor conteo (no la suma).
    assert.match(insiderPage, /Math\.max\(operations\?\.excluded_future_rows \?\? 0, feed\?\.excluded_future_rows \?\? 0\)/);
    assert.match(insiderPage, /insider\.operations\.excludedFutureRows/);
    // Ni el feed ni el agregado lo repiten por seccion.
    assert.doesNotMatch(insiderFeed, /excludedFutureRows/);
    assert.doesNotMatch(insiderOps, /excludedFutureRows/);
});

test('Insider por ticker no duplica Senales y Filings en la vista principal', () => {
    const signalsView = readFileSync('components/insider/InsiderSignalsView.tsx', 'utf8');
    // Una sola vista: las señales son insignias sobre su filing y solo
    // las que no casan con un filing cargado salen como fila propia; no
    // hay segunda lista plegada que repita las mismas operaciones.
    assert.match(signalsView, /unmatchedSignals/);
    assert.doesNotMatch(signalsView, /<details/);
});

// --- Menú superior duplicado (orden de Nicolás 2026-12-13 01:35) ---
// Una sola navegación: lateral en escritorio, cajón en móvil. Ninguna
// barra superior puede repetir destinos que ya están en el menú lateral.
const rootLayout = readFileSync('app/(root)/layout.tsx', 'utf8');
const constants = readFileSync('lib/constants.ts', 'utf8');
const breadcrumbs = readFileSync('components/layout/Breadcrumbs.tsx', 'utf8');
const guidedTour = readFileSync('components/GuidedTour.tsx', 'utf8');
const brainPanelSrc = readFileSync('components/brain/GlobalBrainPanel.tsx', 'utf8');

test('no hay menú superior que duplique el lateral (SectionNav/HubNav/tab-bars de hub)', () => {
    for (const gone of [
        'components/layout/SectionNav.tsx',
        'app/(root)/inversores/_components/HubNav.tsx',
        'app/(root)/inversores/_components/HubLayout.tsx',
        'app/(root)/inversores/layout.tsx',
        'app/(root)/insider/layout.tsx',
        'app/(root)/ownership/layout.tsx',
        'components/portfolio/PortfolioRiskTabs.tsx',
        'components/market/MarketsHubTabs.tsx',
    ]) assert.equal(existsSync(gone), false, `${gone} duplica el menú lateral`);
    assert.doesNotMatch(rootLayout, /SectionNav|HubNav/);
});

test('el menú lateral no repite ningún destino y conserva los del antiguo menú superior', () => {
    const navBlock = constants.slice(constants.indexOf('export const NAV_SECTIONS'), constants.indexOf('export const ROUTE_CATALOG'));
    const hrefs = [...navBlock.matchAll(/href: '([^']+)'/g)].map((m) => m[1]);
    assert.equal(new Set(hrefs).size, hrefs.length, `href duplicado en NAV_SECTIONS: ${hrefs}`);
    for (const href of ['/portfolio/intelligence', '/risk', '/taxes', '/calendar', '/mercados', '/temas', '/cuellos', '/inversores', '/ownership', '/research/news', '/track-record']) {
        assert.ok(hrefs.includes(href), `${href} se perdió al quitar el menú superior`);
    }
});

test('las migas no repiten el título de la página (última miga = H1)', () => {
    assert.match(breadcrumbs, /buildCrumbs\(pathname\)\.slice\(0, -1\)/);
    assert.match(breadcrumbs, /crumbs\.length < 2/);
});

test('el onboarding no solapa el Cerebro: tarjeta a la izquierda y panel acortado', () => {
    assert.match(guidedTour, /current\.key === 'cerebro' \? 'md:left-/);
    assert.match(brainPanelSrc, /tourActive/);
    assert.match(brainPanelSrc, /bottom-\[calc\(17\.5rem/);
});
