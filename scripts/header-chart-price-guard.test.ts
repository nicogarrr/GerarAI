/**
 * Precio cabecera ↔ gráfico (ASTS/BRK.B, cero-bugs 2026-12-17): la
 * cabecera sondea la cotización extendida y el gráfico pintaba la serie
 * diaria del snapshot con otra cifra, otra hora y otra fuente sin
 * declarar sesión. La cotización de cabecera debe llegar al gráfico y
 * reconciliarse allí (header-chart-price), no quedarse en el precio
 * grande.
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const header = readFileSync('components/research/CompanyHeaderQuote.tsx', 'utf8');
const workspace = readFileSync('components/research/CompanyTechnicalWorkspace.tsx', 'utf8');
const chart = readFileSync('components/research/CompanyTechnicalChart.tsx', 'utf8');
const reconcile = readFileSync('lib/market/header-chart-price.ts', 'utf8');

test('la cabecera pasa su cotización al gráfico, no solo el snapshot', () => {
    assert.match(header, /headerQuote=\{showPrice \? quote : null\}/);
    assert.match(workspace, /headerQuote\?: ExtendedQuote \| null/);
    assert.match(chart, /headerQuote\?: ExtendedQuote \| null/);
});

test('el gráfico reconcilia la serie diaria y la lectura con esa cotización', () => {
    assert.match(chart, /reconcileChartWithHeader\(rangeVisible, headerQuoteInput, visibleCurrency\)/);
    assert.match(chart, /reconcileChartWithHeader\(/);
    assert.match(reconcile, /priceSession !== 'regular'/);
    assert.match(reconcile, /mode: 'extended'/);
    assert.match(reconcile, /mode: 'synced'/);
});

test('el precio del gráfico declara sesión, hora y fuente', () => {
    assert.match(chart, /data-testid="chart-price-session"/);
    assert.match(chart, /extendedQuoteLabel\(headerQuote, fmt\.locale\)/);
    assert.match(chart, /research\.headerQuote\.chartClose/);
    assert.match(chart, /research\.headerQuote\.chartLastCandle/);
    assert.match(chart, /data-testid="chart-header-print"/);
    assert.match(chart, /headerPriceDiffers\(headerPrice, lastClose\)/);
});
