// Guard: el monitor denso de watchlist solo pinta datos con fuente propia
// (market_prices), la tabla de fechas de resultados refrescada dos veces al
// dia desde conectores publicos trazables (Yahoo/NASDAQ/manual) o tesis
// publicada. NUNCA una consulta en vivo a un proveedor dentro de la peticion:
// ponia hasta 8 s de red en el TTFB de cada vista de watchlist.
import { readFileSync } from 'node:fs';
import test from 'node:test';
import assert from 'node:assert/strict';

const page = readFileSync('app/(root)/watchlist/page.tsx', 'utf8');
const actions = readFileSync('lib/actions/watchlist.actions.ts', 'utf8');
const route = readFileSync('data-engine/app/api/routes/watchlist.py', 'utf8');

test('watchlist page consume el endpoint monitor del backend', () => {
    assert.match(actions, /\/api\/watchlist\/monitor\?tickers=/);
    assert.match(page, /getWatchlistMonitor/);
});

test('proximos resultados y chip 52 semanas vienen del monitor, no hardcodeados', () => {
    const wl = JSON.parse(readFileSync('lib/i18n/messages/es/watchlist.json', 'utf8')).page;
    assert.ok(page.includes("t('watchlist.page.sort.earnings')") && wl.sort.earnings === 'Próx. resultados');
    assert.ok(page.includes("t('watchlist.page.low52')") && wl.low52 === 'Mínimo 52 sem');
    assert.match(route, /EarningsDate/);
    assert.match(route, /is_fresh/);
    assert.doesNotMatch(route, /fetch_earnings_range/);
    assert.match(route, /MarketPrice/);
});

test('el recuento sobre/infravaloradas usa el valor justo ÚNICO con su procedencia', () => {
    const service = readFileSync('data-engine/app/services/fair_value_service.py', 'utf8');
    // La tesis solo cuenta si está PUBLICADA y tiene expected_value real.
    assert.match(service, /status == "published"/);
    assert.match(service, /expected_value\.isnot\(None\)/);
    // El monitor no calcula su propio valor justo: lee el servicio compartido.
    assert.match(route, /resolve_fair_values\(db, companies\)/);
    assert.match(route, /"fair_value_source": reading\["source"\]/);
    // La procedencia cuenta los valores publicables de toda la lista,
    // no el subconjunto con puesto relativo del encabezado.
    assert.match(page, /t\('watchlist\.page\.fairValue\.byThesis', \{ count: breakdown\.byThesis \}\)/);
    assert.match(page, /t\('watchlist\.page\.fairValue\.byEngine', \{ count: breakdown\.byEngine \}\)/);
    assert.match(page, /breakdown\.covered > 0 \? <InfoTip[^>]*><p>\{t\('watchlist\.page\.overview\.sourceNote', \{ labels: breakdown\.labels\.join\(' \/ '\), source: sourceNote, covered: breakdown\.covered \}\)/);
    const wl = JSON.parse(readFileSync('lib/i18n/messages/es/watchlist.json', 'utf8')).page;
    for (const locale of ['es', 'en']) {
        const { page: { overview } } = JSON.parse(readFileSync(`lib/i18n/messages/${locale}/watchlist.json`, 'utf8'));
        assert.match(overview.sourceNote, /\{covered\}[^{}]*\{labels\}[^{}]*\{source\}/);
    }
    assert.match(wl.fairValue.byThesis, /\{count\} con tesis publicada/);
    assert.match(wl.fairValue.byEngine, /\{count\} con el motor de valoración/);
    assert.doesNotMatch(wl.fairValue.summary, /\{source\}/);
});

test('inicio y screener leen el mismo valor justo único, con etiqueta', () => {
    const screener = readFileSync('lib/actions/screener.actions.ts', 'utf8');
    // La tarjeta de oportunidades vive en su chunk dynamic(ssr:false) desde #7758.
    const home = readFileSync('components/home/HomeOpportunitiesSection.tsx', 'utf8');
    assert.match(screener, /\/fair-value`/);
    assert.match(home, /home\.opportunities\.source/);
    const dict = JSON.parse(readFileSync('lib/i18n/messages/es/home.json', 'utf8'));
    assert.equal(dict.opportunities.source, 'Fuente: {label}');
});

test('sin URLs de proveedor construidas a mano en el frontend', () => {
    assert.doesNotMatch(page, /nasdaq\.com|finance\.yahoo\.com/);
});

test('el resumen del monitor reserva su altura mientras llega por streaming (sin CLS)', () => {
    // Sin la reserva, la llegada de la franja "Según el valor justo…" empujaba
    // título, botón de alta y tabla: CLS 0.164-0.176 medido en prod a 390x844
    // (17-nov-2026). Las min-h cubren la franja larga medida (167 chars):
    // 4 líneas bajo 344px de contenedor, 3 bajo 640, 2 bajo 1216, 1 por encima.
    assert.match(page, /const rankSummarySlotClass = "min-h-20 text-sm leading-5 @min-\[344px\]:min-h-15 @min-\[640px\]:min-h-10 @min-\[1216px\]:min-h-5"/);
    // La franja resuelta lleva LAS MISMAS min-h: sin ellas, al ser mas corta
    // que la reserva, el contenido subia al llegar (replica medida 17-nov-2026).
    assert.match(page, /className=\{`\$\{rankSummarySlotClass\} font-medium text-gray-400`\}/);
    // Sin ranks validos (ranked=0) la franja resuelve a la misma reserva, no a
    // null: con null la reserva colapsaba al resolver el stream y el contenido
    // subia.
    assert.match(page, /return rankSummarySlot;/);
    // Con watchlist vacia no hay franja posible: no se reserva nada.
    assert.match(page, /watchlistStocks\.length > 0 && monitorEl\(rankSummaryEl, rankSummarySlot\)/);
    // La cabecera se rige por ancho disponible (@container), no de ventana, y
    // la reserva se dimensiona con la franja larga medida (167 chars reales):
    // por breakpoint de ventana quedaba corta con el sidebar expandido.
    assert.match(page, /<div className="@container flex min-w-0 flex-wrap items-center justify-between gap-3">/);
    // El boton de alta vive siempre en su propia fila (columna w-full): en
    // linea con la franja, su wrap variaba con el largo del texto (+56px
    // medidos en replica a 1440 con la franja larga, 17-nov-2026).
    assert.match(page, /<div className="min-w-0 w-full">/);
});

test('el monitor degrada por lotes con cache, no todo-o-nada sin cache', () => {
    // Fallo 2026-12-16: 47 empresas en una sola peticion sin cache en el
    // backend; un timeout dejaba toda la lista en N/D y la siguiente carga
    // recomputaba lo mismo. Lotes de 12 ordenados, concurrencia acotada,
    // reintento partido y cache Redis por tenant/dia en el backend.
    const monitorRead = readFileSync('lib/watchlist/monitor-read.ts', 'utf8');
    assert.match(monitorRead, /MONITOR_CHUNK_SIZE = 12/);
    assert.match(monitorRead, /MONITOR_CONCURRENCY = 3/);
    assert.match(actions, /mapWithConcurrency\(chunks, MONITOR_CONCURRENCY/);
    assert.match(actions, /fetchMonitorChunk\(chunk\.slice\(0, mid\), false\)/);
    assert.match(actions, /monitorSingleflight\.run/);
    assert.match(route, /watchlist_monitor",\n    ttl=WATCHLIST_MONITOR_CACHE_TTL/);
    assert.match(route, /extract_tenant=tenant_from_first_db_arg,\n\)\ndef _watchlist_monitor_payload/);
    assert.match(route, /","\.join\(sorted\(wanted\)\)/);
});
