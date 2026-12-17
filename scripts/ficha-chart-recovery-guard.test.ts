/**
 * Frente ficha muerta (17-dic-2026): pestaña que no responde, precio N/D
 * y gráfico en fallo eran tres caras del mismo problema de recuperación.
 * 1. Un solo timeout del master al pedir la identidad de listado dejaba
 *    la ficha sin símbolo verificado: precio N/D e historial vacío.
 * 2. El motor del gráfico que tardaba más del límite se descartaba al
 *    llegar: «fallo» permanente aunque el chunk ya estuviera cargado.
 * 3. Una barra duplicada/desordenada hacía lanzar setData sin captura y
 *    el error tumbaba la pestaña entera, no solo el gráfico.
 * 4. La apertura fechada fuera del [low, high] servido dejaba la vela
 *    incoherente (OHLC en N/D, velas caídas a línea).
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
// @ts-expect-error explicit extension required for node strip types
import { reconcileChartWithHeader } from '../lib/market/header-chart-price.ts';

const market = readFileSync('lib/actions/market-workspace.actions.ts', 'utf8');
const chart = readFileSync('components/research/CompanyTechnicalChart.tsx', 'utf8');

test('la identidad de listado se reintenta una vez ante fallo transitorio', () => {
    assert.match(market, /for \(let attempt = 0; attempt < 2; attempt\+\+\)/);
    assert.match(market, /response\.status === 429 \|\| response\.status >= 500/);
});

test('un motor de gráfico tardío se pinta y limpia el error', () => {
    assert.doesNotMatch(chart, /expired/);
    assert.match(chart, /setError\(false\); setReady\(true\)/);
});

test('las barras se sanean antes de setData y el fallo queda en el gráfico', () => {
    assert.match(chart, /const byTime = new Map<string \| number/);
    assert.match(chart, /const effectiveCandleMode = candleMode && chartBars\.length > 1 && chartBars\.every\(hasOHLC\)/);
    assert.match(chart, /current\.line\.setData\(effectiveCandleMode \? \[\] : chartBars\.map/);
    assert.match(chart, /\} catch \{\n\s+\/\/ Un fallo del motor al pintar degrada/);
});

test('la apertura y el precio fechados no fabrican extremos reconciliados', () => {
    const bars = [{ date: '2026-12-16', open: 103, high: 106, low: 101, close: 105, volume: 12 }];
    const quote = {
        price: 108.5, currency: 'USD', timestamp: Date.parse('2026-12-17T18:39:00Z') / 1000,
        tradingDate: '2026-12-17', priceSession: 'regular',
        open: 112, high: 109, low: 105.5, metricsSession: '2026-12-17',
    };
    const out = reconcileChartWithHeader(bars, quote, 'USD');
    assert.equal(out.bars.at(-1)?.high, null);
    assert.equal(out.bars.at(-1)?.low, 105.5);
    for (const series of [bars, [...bars, { date: '2026-12-17', open: 106, high: null, low: null, close: 107, volume: 1 }]]) {
        const partial = reconcileChartWithHeader(series, { ...quote, open: 106, high: null, low: null }, 'USD');
        assert.equal(partial.bars.at(-1)?.close, 108.5);
        assert.equal(partial.bars.at(-1)?.open, 106);
        assert.equal(partial.bars.at(-1)?.high, null);
        assert.equal(partial.bars.at(-1)?.low, null);
    }
});
