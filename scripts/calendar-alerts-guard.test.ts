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
    assert.match(route, /watchlist_us_tickers/);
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
    assert.match(route, /if held_us or watch_us:[\s\S]*?asyncio\.gather\(\s*calendar_connector\.fetch_earnings_range\(start, end\),[\s\S]*?calendar_connector\.fetch_dividends_range\(start, end\),/);
    assert.match(route, /catalyst_service\.fetch_filing_deadlines\(\s*held_us,[\s\S]*?\)\s*if held_us\s*else _empty_connector\(\)/);
});

test('/alerts enlaza al calendario de resultados', () => {
    assert.match(alertsPage, /href="\/calendar\/resultados"/);
});

test('Calendarios: SectionNav se oculta (CalendarTabs es la única barra) con las 3 pestañas enfocadas de #7302', () => {
    const sectionNav = readFileSync('components/layout/SectionNav.tsx', 'utf8');
    const tabs = readFileSync('components/calendar/CalendarTabs.tsx', 'utf8');
    assert.match(sectionNav, /CALENDAR_ROUTES=\['\/calendar','\/macro-calendar','\/corporate-actions'\]/);
    // #7302 (9-dic, decisión del producto): tres pestañas enfocadas y FUERA el
    // tab Cartera. Se fija el orden y la ausencia de /portfolio como pestaña.
    // Un solo regex sobre la secuencia completa: reordenar pestañas también
    // rompe el guard (gap M3 del auditor de #7422).
    assert.match(tabs, /\["\/calendar", 'calendar\.tabs\.catalizadores'\],[\s\S]*?\["\/calendar\/resultados", 'calendar\.tabs\.resultados'\],\s*\["\/calendar\/dividendos", 'calendar\.tabs\.dividendos'\],\s*\["\/calendar\/ipos", 'calendar\.tabs\.ipos'\],\s*\["\/macro-calendar", 'calendar\.tabs\.macro'\],\s*\["\/calendar\/suscripcion", 'calendar\.tabs\.suscripcion'\],/);
    assert.doesNotMatch(tabs, /\/portfolio/);
    assert.equal(esCalendar.tabs.catalizadores, 'Catalizadores');
    assert.equal(esCalendar.tabs.macro, 'Macro y 8-K');
    assert.equal(esCalendar.tabs.suscripcion, 'Suscribir');
});
