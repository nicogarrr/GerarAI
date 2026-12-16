import { readFileSync } from 'node:fs';
import test from 'node:test';
import assert from 'node:assert/strict';

// @ts-expect-error TS5097: la extension explicita la exige node --experimental-strip-types.
import { companyDisplayName } from '../lib/company-display.ts';

// Auditoria 15-dic-2026 (screener/ProPicks/Explorar): tickers sin nombre por
// defecto en movil, puntuaciones sin frase llana, «Top 12» que parecia lista
// de compra y fechas mezcladas sin decir de quien es cada una.

test('companyDisplayName: nombre real legible; sin nombre o nombre=ticker, N/D explicito', () => {
    assert.equal(companyDisplayName('COCA-COLA CO', 'KO'), 'Coca-Cola Co');
    assert.equal(companyDisplayName('Apple Inc', 'AAPL'), 'Apple Inc');
    assert.equal(companyDisplayName('', 'AAPL'), 'N/D');
    assert.equal(companyDisplayName(null, 'AAPL'), 'N/D');
    assert.equal(companyDisplayName('AAPL', 'aapl'), 'N/D');
    assert.equal(companyDisplayName(undefined, undefined, 'en'), 'N/A');
});

test('screener: la columna Nombre nace visible tambien en movil (priority)', () => {
    const page = readFileSync('app/(root)/screener/page.tsx', 'utf8');
    assert.match(page, /key: 'name'[^}]*priority: true/);
    assert.match(page, /key: 'mktcap'[^}]*priority: true/);
    assert.ok(page.includes('companyDisplayName(r.name, r.symbol, locale)'));
});

test('movers, filtros guardados, ProPicks y Explorar pintan siempre el nombre', () => {
    for (const path of [
        'components/market/MoversTable.tsx',
        'components/screeners/ScreenersWorkspace.tsx',
        'components/proPicks/EnhancedProPicksContent.tsx',
        'components/discover/DiscoverRecommendations.tsx',
    ]) {
        assert.ok(readFileSync(path, 'utf8').includes('companyDisplayName('), path);
    }
});

test('ProPicks/Explorar: lenguaje de investigacion y glosario visible, no tras la (i)', () => {
    const es = JSON.parse(readFileSync('lib/i18n/messages/es/propicks.json', 'utf8'));
    const en = JSON.parse(readFileSync('lib/i18n/messages/en/propicks.json', 'utf8'));
    assert.match(es.content.top, /para investigar/);
    assert.match(en.content.top, /to research/);
    assert.match(es.content.researchLine, /no para comprar/);
    assert.match(es.content.researchLine, /0-100/);
    assert.doesNotMatch(es.content.gemBadge, /JOYA/);
    assert.doesNotMatch(es.content.appliedSummary, /Acciones seleccionadas/);
    for (const path of ['components/proPicks/EnhancedProPicksContent.tsx', 'components/discover/DiscoverRecommendations.tsx']) {
        assert.ok(readFileSync(path, 'utf8').includes("t('propicks.content.researchLine')"), path);
    }
});

test('fechas con dueno: corte del embudo, dato de la empresa y estimacion fechada', () => {
    const esPropicks = JSON.parse(readFileSync('lib/i18n/messages/es/propicks.json', 'utf8'));
    const esDiscover = JSON.parse(readFileSync('lib/i18n/messages/es/discover.json', 'utf8'));
    assert.match(esPropicks.content.dataAsOf, /Corte del embudo/);
    assert.match(esPropicks.content.upsideCue, /estimación del embudo del/);
    // #9823: Explorar prioriza el corte real y no mezcla fechas — la fecha
    // visible es SIEMPRE la del embudo (propicks.content.dataAsOf) y, si se
    // muestra la anterior, va declarada como «Corte anterior». La antigua
    // clave discover.dataAsOf («Dato de la empresa») desaparece con el rework.
    assert.match(esDiscover.recommendations.previousAsOf, /Corte anterior/);
    assert.ok(!('dataAsOf' in esDiscover.recommendations));
    const discover = readFileSync('components/discover/DiscoverRecommendations.tsx', 'utf8');
    assert.ok(discover.includes("t(previous ? 'discover.recommendations.previousAsOf' : 'propicks.content.dataAsOf'"));
    assert.doesNotMatch(esDiscover.recommendations.scoreExplain, /Ideas de abajo/);
});

test('screener de filtros: puntuacion/cobertura/confianza explicadas en llano en linea', () => {
    const es = JSON.parse(readFileSync('lib/i18n/messages/es/screener.json', 'utf8'));
    assert.match(es.screens.scoreExplain, /no es una recomendación de compra/);
    assert.match(es.screens.colProScore, /0-100/);
    const workspace = readFileSync('components/screeners/ScreenersWorkspace.tsx', 'utf8');
    assert.ok(workspace.includes("t('screener.screens.scoreExplain')"));
});

test('rendimiento de tabla: filas/tarjetas con content-visibility y ColumnToggle sin relecturas', () => {
    for (const path of [
        'app/(root)/screener/page.tsx',
        'components/market/MoversTable.tsx',
        'components/screeners/ScreenersWorkspace.tsx',
        'components/proPicks/EnhancedProPicksContent.tsx',
        'components/discover/DiscoverRecommendations.tsx',
    ]) {
        assert.ok(readFileSync(path, 'utf8').includes('content-visibility:auto'), path);
    }
    const toggle = readFileSync('components/tables/ColumnToggle.tsx', 'utf8');
    assert.ok(toggle.includes('columnsKey'), 'la dependencia debe ser la clave estable, no la identidad del array');
    assert.doesNotMatch(toggle, /\}, \[tableId, columns\]\);/);
});
