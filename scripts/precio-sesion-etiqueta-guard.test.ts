import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

// Retest dd8df1b4 (frente 6/6): precios de sesiones distintas sin fecha ni
// sesión visible. La causa raíz no era falta de dato: cada productor ya
// traía la sesión (trading_date, closeDate/cd, as_of, priceAsOf, tradingDate)
// y la proyección intermedia la descartaba antes de pintar. Esta guarda fija
// que la fecha viaja del productor a la superficie en cada caso.
const read = (path: string) => readFileSync(path, 'utf8');

test('comparador: precio, variación y cierre anterior declaran su sesión', () => {
    const compare = read('components/search/CompareView.tsx');
    assert.match(compare, /quoteObservationLabel\(quote/, 'precio con etiqueta de sesión de la ficha');
    assert.match(compare, /quoteChangeBasis\(quote\)/, 'base de la variación fechada');
    assert.match(compare, /previous_close_date/, 'cierre anterior con su fecha');
    assert.match(compare, /research\.dateMissing/, 'sin fecha se declara, no se calla');
});

test('oportunidades de Inicio: la sesión del precio no se descarta en el sondeo', () => {
    assert.match(read('lib/market/probe-quote.ts'), /priceAsOf: quote\.closeDate/, 'probe conserva cd');
    assert.match(read('lib/actions/home-overview.actions.ts'), /priceAsOf: listing\.priceAsOf/, 'oportunidad lleva la sesión');
    assert.match(read('components/home/HomeOpportunitiesSection.tsx'), /home\.watchlist\.close/, 'tarjeta pinta «Cierre <fecha>»');
});

test('deals: la lista conserva as_of/source como el detalle', () => {
    assert.match(read('lib/actions/public-deals.actions.ts'), /as_of: z\.iso\.date\(\)/, 'zod no descarta as_of');
    assert.match(read('components/deals/DealsList.tsx'), /discover\.deals\.currentAsOf/, 'lista fecha el precio actual');
});

test('tarjetas de valoración: el veredicto fecha el precio en las tres pantallas', () => {
    assert.match(read('components/research/ValuationSummaryGrid.tsx'), /quote\.priceAsOf/, 'veredicto con sesión');
    assert.match(read('lib/watchlist/summary-quotes.ts'), /priceAsOf: stock\.priceAsOf/, 'watchlist pasa la sesión');
    assert.match(read('app/(root)/screener/page.tsx'), /priceAsOf: s\.priceDate/, 'screener pasa la sesión');
    assert.match(read('app/(root)/portfolio/page.tsx'), /priceAsOf: h\.asOf/, 'cartera pasa la sesión');
});

test('Inicio y alertas: precio por acción y precio actual con sesión', () => {
    assert.match(read('components/PersonalizedOverview.tsx'), /research\.sessionDate.*formatMarketDate\(h\.asOf\)/s, 'posición de Inicio fechada');
    assert.match(read('components/alerts/AlertsManager.tsx'), /currentQuote\.tradingDate/, 'alerta fecha el precio actual');
});
