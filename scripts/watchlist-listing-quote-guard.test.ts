/**
 * F253/F254: la watchlist (página y panel de /inicio) pedía la cotización con
 * el ticker DESNUDO a Finnhub: para un emisor no-US eso devuelve el gemelo
 * americano (ASML salía a 1.743,94 US$ mientras research muestra Amsterdam a
 * 1.522,60 €) u OTRO emisor (ALM -> Almonty), y AENA salía «sin datos» pese
 * a tener cotización vía .MC. Además el precio se formateaba SIEMPRE como
 * USD. Contrato: el símbolo y la divisa los decide el master
 * (quoteSymbolFor + getResearchCompanyBasics) vía getWatchlistEntryData.
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const page = readFileSync('app/(root)/watchlist/page.tsx', 'utf8');
const overview = `${readFileSync('components/PersonalizedOverview.tsx', 'utf8')}\n${readFileSync('lib/actions/home-overview.actions.ts', 'utf8')}`;
const action = readFileSync('lib/actions/watchlist.actions.ts', 'utf8');

for (const [name, src] of [['watchlist page', page], ['inicio overview', overview]] as const) {
    test(`${name}: cotización vía getWatchlistEntryData (master), nunca ticker desnudo`, () => {
        assert.match(src, /getWatchlistEntryData/);
        assert.ok(
            !/getStockFinancialData\(item\.symbol\)|getStockQuote\(item\.symbol\)/.test(src),
            'el ticker desnudo resuelve en la línea US (ADR u homónimo)',
        );
    });

    test(`${name}: el precio nunca se formatea con USD asumido`, () => {
        assert.ok(
            !/format(Price|Money)\(stock\.price,\s*'USD'\)|format(Price|Money)\(stock\.price\)/.test(src),
            'un «US$» asumido contradice la divisa real del listado',
        );
    });
}

test('la acción resuelve símbolo y divisa con el master', () => {
    assert.match(action, /quoteSymbolFor\(basics, normalized\)/);
    assert.match(action, /getResearchCompanyBasics\(normalized\)/);
});

test('métricas Finnhub solo para líneas US (nunca del ADR ni de un homónimo)', () => {
    // La variante cambia (getStockValuationBasics: solo profile2+metric, sin /quote
    // duplicada ni /price-target); la condición que fija el guard se mantiene:
    // métricas Finnhub SOLO para líneas US, nunca del ADR ni de un homónimo.
    // r5-valor3: con su propio tope de lectura (lib/watchlist/read-budget); fuera de US, nada.
    // El perfil se pide únicamente en la línea US y cuando falta el nombre del master.
    assert.match(action, /usListing && !basics\.name\?\.trim\(\)\s*\?\s*withinBudget\(getStockValuationBasics\(normalized\), WATCHLIST_QUOTE_BUDGET_MS\)\s*:\s*Promise\.resolve\(\{ value: null, timedOut: false \}\)/);
});

test('sin correspondencia validada: «sin datos», nunca el ticker desnudo', () => {
    // Sin línea validada no se cotiza nada (ni el gemelo US ni un sufijo
    // adivinado); solo se añaden las cifras propias del backend (cap/PER de su
    // base, que no dependen de la cotización: r5-valor2, AIR.PA 11-nov-2026).
    assert.match(action, /const backendMetrics = fetchBackendMetrics\(normalized\);/);
    const guard = 'if (!quoteSymbol) return withBackendMetrics(base, await backendMetrics);';
    assert.ok(action.includes(guard) && action.indexOf(guard) < action.indexOf('getStockQuote(quoteSymbol)'));
    const helper = action.slice(action.indexOf('function withBackendMetrics'), action.indexOf('export async function getWatchlistEntryData'));
    assert.ok(helper.length > 0 && !/getStockQuote|getStockValuationBasics/.test(helper), 'sin línea validada no se pide cotización ni métricas Finnhub');
    assert.match(helper, /price: null|\.\.\.base/);
});

test('la divisa visible la pone solo el master: nunca un USD inventado', () => {
    assert.match(action, /currency: base\.currency/);
    assert.ok(!/\? 'USD' : null/.test(action), 'asumir USD sin divisa real contradice F253');
});

test('el market cap declara su divisa (formato multi-divisa con la divisa real)', () => {
    assert.equal(
        // A19 (#8164): divisa propia del cap con fallback a la de la linea.
        page.match(/stock\.marketCap !== null \? formatMarketCap\(stock\.marketCap, stock\.marketCapCurrency \?\? stock\.currency\) : emptyCell\(\(\(\) => \{ const r = marketCapGapReason\(stock\);/g)?.length ?? 0,
        1,
        'fila única (tabla responsiva, 2026-11-14): valor con divisa real solo con dato; null es NA pelado',
    );
    assert.ok(
        !/formatMarketCapUsd\(stock\.marketCap\)/.test(page),
        'el cap ya no es solo-US (respaldo backend): formatear siempre en $ inventaría la divisa',
    );
});
