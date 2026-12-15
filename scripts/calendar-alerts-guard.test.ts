// Guard pieza 5: calendario de resultados (cartera + watchlist US) y alertas
// en un solo sitio (/calendar), con origen etiquetado y degradacion honesta.
import { readFileSync } from 'node:fs';
import test from 'node:test';
import assert from 'node:assert/strict';

const page = readFileSync('app/(root)/calendar/page.tsx', 'utf8') + readFileSync('components/calendar/CalendarEvents.tsx', 'utf8');
// Las cadenas visibles viven en el diccionario i18n (carril C); los
// componentes las referencian por clave. El guard verifica ambos extremos.
const esCalendar = JSON.parse(readFileSync('lib/i18n/messages/es/calendar.json', 'utf8'));
const route = readFileSync('data-engine/app/api/routes/calendar.py', 'utf8');
const service = readFileSync('data-engine/app/services/catalyst_calendar_service.py', 'utf8');
const alertsPage = readFileSync('app/(root)/alerts/page.tsx', 'utf8');

test('el calendario cruza resultados de watchlist US etiquetados por origen', () => {
    // La consulta conjunta devuelve primero las cotizadas en EE. UU.
    // Comprobar el cableado, no el nombre del lector individual retirado.
    assert.match(route, /watch_us_, watch_all_ = catalyst_service\.watchlist_tickers_both\(db, held_, held_us_\)/);
    assert.match(route, /watchlist_us=watch_us,\s*watchlist=watch_all,/);
    assert.match(service, /"origin": "cartera" if in_held else "watchlist"/);
    assert.match(page, /event\.origin === 'watchlist'/);
});

test('los enlaces antiguos redirigen al único gestor de alertas', () => {
    assert.match(page, /params.view === 'alertas'/);
    assert.doesNotMatch(page, /AlertsManager/);
    assert.match(page, /redirect\(`/);
    assert.match(alertsPage, /<AlertsManager/);
    assert.match(page, /calendar\.catalysts\.headerTitle/);
    assert.equal(esCalendar.catalysts.headerTitle, 'Catalizadores de tu cartera');
});

test('resultados y ex-dividendos para cartera o seguimiento US; plazos SEC solo de cartera', () => {
    // Forma vigente: futures con deadline compartido (las lecturas locales
    // corren durante la espera a NASDAQ/SEC), no un gather posicional.
    assert.match(route, /if held_us or watch_us:[\s\S]*?"earnings": asyncio\.ensure_future\(\s*calendar_connector\.fetch_earnings_range\(start, end\)\),[\s\S]*?"dividends": asyncio\.ensure_future\(\s*calendar_connector\.fetch_dividends_range\(start, end\)\),/);
    assert.match(route, /catalyst_service\.fetch_filing_deadlines\(\s*held_us,[\s\S]*?\)\s*if held_us\s*else _empty_connector\(\)/);
});

test('/alerts enlaza al calendario de resultados', () => {
    assert.match(alertsPage, /href="\/calendar\/resultados"/);
});

test('Calendarios: una única barra compartida y siete destinos en el orden previsto', () => {
    const shell = readFileSync('app/(root)/layout.tsx', 'utf8');
    const shared = readFileSync('components/calendar/CalendariosLayout.tsx', 'utf8');
    const tabs = readFileSync('components/calendar/CalendarTabs.tsx', 'utf8');
    assert.doesNotMatch(shell, /<(?:SectionNav|CalendarTabs|CalendariosLayout)\b/);
    assert.doesNotMatch(shared, /<SectionNav\b/);
    assert.equal(shared.match(/<CalendarTabs\b/g)?.length, 1);
    for (const route of ['calendar', 'macro-calendar', 'corporate-actions']) {
        const layout = readFileSync(`app/(root)/${route}/layout.tsx`, 'utf8');
        assert.equal(layout.match(/<CalendariosLayout\b/g)?.length, 1);
        assert.doesNotMatch(layout, /<(?:SectionNav|CalendarTabs)\b/);
    }
    // #7302 mantiene Cartera fuera. Comprueba también el orden de tabulación
    // (#7422) y que cada destino siga asociado a su propia etiqueta.
    const destinations = Array.from(
        tabs.matchAll(/\[["'](\/[^"']+)["'],\s*["']calendar\.tabs\.(\w+)["']\]/g),
        ([, href, key]) => [href, key],
    );
    assert.deepEqual(destinations, [
        ['/calendar', 'catalizadores'],
        ['/calendar/resultados', 'resultados'],
        ['/calendar/dividendos', 'dividendos'],
        ['/calendar/ipos', 'ipos'],
        ['/macro-calendar', 'macro'],
        ['/corporate-actions', 'accionesCorporativas'],
        ['/calendar/suscripcion', 'suscripcion'],
    ]);
    assert.doesNotMatch(tabs, /\/portfolio/);
    assert.equal(esCalendar.tabs.catalizadores, 'Catalizadores');
    assert.equal(esCalendar.tabs.macro, 'Macro y 8-K');
    assert.equal(esCalendar.tabs.accionesCorporativas, 'Acciones corporativas');
    assert.equal(esCalendar.tabs.suscripcion, 'Suscribir');
});
