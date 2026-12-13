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

test('Calendarios: una única barra compartida y seis destinos en el orden previsto', () => {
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
    // #7302 mantiene Cartera fuera de las pestañas. Resultados, Dividendos
    // e IPOs tienen ahora destinos propios, en este orden.
    // Un solo regex sobre la secuencia completa: reordenar pestañas también
    // rompe el guard (gap M3 del auditor de #7422).
    assert.match(tabs, /\["\/calendar", 'calendar\.tabs\.catalizadores'\],[\s\S]*?\["\/calendar\/resultados", 'calendar\.tabs\.resultados'\],\s*\["\/calendar\/dividendos", 'calendar\.tabs\.dividendos'\],\s*\["\/calendar\/ipos", 'calendar\.tabs\.ipos'\],\s*\["\/macro-calendar", 'calendar\.tabs\.macro'\],\s*\["\/calendar\/suscripcion", 'calendar\.tabs\.suscripcion'\],/);
    assert.equal(tabs.match(/\["\/[^"]+", 'calendar\.tabs\./g)?.length, 6);
    assert.doesNotMatch(tabs, /\/portfolio/);
    assert.equal(esCalendar.tabs.catalizadores, 'Catalizadores');
    assert.equal(esCalendar.tabs.macro, 'Macro y 8-K');
    assert.equal(esCalendar.tabs.suscripcion, 'Suscribir');
});
