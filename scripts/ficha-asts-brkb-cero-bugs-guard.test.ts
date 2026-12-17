/**
 * Frente A ficha ASTS/BRK.B (17-dic-2026): cinco bugs de primera pantalla.
 * 1. Carrera de arranque frío: la semilla SSR se consumía al primer efecto
 *    y el doble montaje la descartaba (destello N/D + relectura).
 * 2. PER N/D persistente: sin precio en SSR quedaba N/D para siempre y con
 *    BPA negativo el motivo era un genérico «no se pudo consultar».
 * 3. Premercado con hora antigua: sondeo de 5 min y edad reiniciada al
 *    montar, con caché backend de solo 60 s.
 * 4. Diálogo del día: «Cierre» también para la sesión en curso sin cerrar.
 * 5. «1 eventos» en el botón del readout, chips y contadores.
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const header = readFileSync('components/research/CompanyHeaderQuote.tsx', 'utf8');
const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
const livePer = readFileSync('components/research/LiveCanonicalPer.tsx', 'utf8');
const chart = readFileSync('components/research/CompanyTechnicalChart.tsx', 'utf8');
const panel = readFileSync('components/research/PriceEventsPanel.tsx', 'utf8');
const es = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8'));
const en = JSON.parse(readFileSync('lib/i18n/messages/en/research.json', 'utf8'));

test('la semilla SSR va atada al símbolo y no se consume al primer efecto', () => {
    assert.match(header, /serverQuoteRef = useRef<\{ ticker: string; quote: ExtendedQuote \| null \}>/);
    assert.doesNotMatch(header, /serverQuoteRef\.current = null/);
    // Un error transitorio no borra el último precio fechado.
    assert.doesNotMatch(header, /setQuote\(null\); \/\/ No stale-on-error/);
});

test('el sondeo en sesión activa refresca cada ~60 s desde fetched_at', () => {
    assert.match(header, /seeded\.fetched_at \* 1000/);
    assert.match(header, /Date\.now\(\) - lastRead < 55_000/);
    assert.match(header, /\}, 60_000\);/);
    assert.doesNotMatch(header, /300_000/);
});

test('el PER declara su motivo y se recupera en cliente si faltó el precio', () => {
    assert.match(page, /research\.fichaPerNegativeEps/);
    assert.match(page, /research\.fichaPerNoEps/);
    assert.match(page, /<LiveCanonicalPer/);
    assert.match(livePer, /eps\.value > 0/);
    assert.match(livePer, /canonicalPer\(price, eps, adr\)/);
    assert.match(es.fichaPerNegativeEps, /negativo/);
    assert.match(en.fichaPerNegativeEps, /negative/);
});

test('el diálogo del día solo dice «Cierre» si la sesión ya cerró', () => {
    assert.match(chart, /selectedDayClosed \? 'research\.chart\.dayClose' : 'research\.chart\.dayLastPrice'/);
    assert.match(chart, /isClosedCandle\(focusedBar\.date/);
    assert.match(es.chart.dayLastPrice, /sesión sin cerrar/);
});

test('un evento se dice en singular en botón, chips y contadores', () => {
    assert.match(chart, /readoutMarker\.count === 1 \? 'research\.chart\.dayChipAriaOne'/);
    assert.match(panel, /count === 1 \? 'research\.chart\.dayChipAriaOne'/);
    assert.match(panel, /shown\.length === 1 \? 'research\.chart\.eventsShowingOne'/);
    assert.match(es.chart.dayChipAriaOne, /\{count\} evento,/);
    assert.match(es.chart.eventsShowingOne, /de \{total\} evento$/);
    assert.match(es.chart.eventsNoticeOne, /\{total\} evento guardado/);
    assert.match(en.chart.dayChipAriaOne, /\{count\} event,/);
});
