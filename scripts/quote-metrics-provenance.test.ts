import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
// @ts-expect-error TS5097: extensión necesaria en node --experimental-strip-types.
import { datedQuoteMetrics } from '../lib/market/quote-metrics.ts';
// @ts-expect-error TS5097: explicit extension for node strip-types.
import { reconcileHeaderMetrics } from '../lib/market/header-metrics.ts';
const quote = { source: 'Finnhub' as const, t: 1791298800, o: 20, h: 22, l: 19, pc: 18 };
describe('procedencia OHLC', () => {
    it('quote descartada y cierre de vela no se mezclan', () => {
        const m = datedQuoteMetrics(quote, false);
        assert.equal(m.open, null); assert.equal(m.high, null); assert.equal(m.low, null);
        assert.equal(m.source, null); assert.equal(m.timestamp, null);
    });
    it('fallback Yahoo o proveedor sin timestamp no publica métricas', () => {
        for (const q of [{ ...quote, t: null }, { ...quote, source: undefined }, { ...quote, source: 'Yahoo Finance' as const }, null]) {
            assert.equal(datedQuoteMetrics(q, true).open, null);
        }
    });
    it('quote saneada conocida conserva timestamp y fuente, pc sin fecha propia no se publica', () => {
        const m = datedQuoteMetrics(quote, true);
        assert.equal(m.open, 20); assert.equal(m.high, 22); assert.equal(m.low, 19);
        assert.equal(m.source, 'Finnhub'); assert.equal(m.timestamp, quote.t);
        assert.equal(m.previousClose, null);
    });
    it('acción usa el filtro y UI exige metadata fechada', () => {
        const action = readFileSync('lib/actions/market-workspace.actions.ts', 'utf8');
        assert.match(action, /datedQuoteMetrics\(quote, quoteUsable\)/);
        assert.match(action, /metricsSession: metrics.timestamp \? sessionDateEt\(metrics.timestamp\)/);
        assert.doesNotMatch(action, /open: quote\?\.o/);
        const ui = readFileSync('components/research/CompanyHeaderQuote.tsx', 'utf8');
        assert.match(ui, /const metrics = reconcileHeaderMetrics\(\{[\s\S]*?metricsSession: quote\.metrics_session, metricsTimestamp: quote\.metrics_timestamp,[\s\S]*?history: snapshot\.history,\s*chartCurrency: fallbackCurrency,/);
        for (const metric of ['open', 'high', 'low', 'previousClose']) {
            assert.ok(ui.includes(`, metrics.${metric}]`), `la métrica visible se debe reconciliar: ${metric}`);
        }
        assert.doesNotMatch(ui, /\['Cierre anterior', quote\?\./);
        const undated = { open: 20, high: 22, low: 19, previousClose: 18, currency: 'GBP' };
        const history = [{ date: '2026-10-07', close: 1700 }, { date: '2026-10-08', open: 2010, high: 2200, low: 1900, close: 2100 }];
        const mismatched = reconcileHeaderMetrics({ quote: undated, history, chartCurrency: 'GBp' });
        assert.deepEqual([mismatched.source, mismatched.open, mismatched.high, mismatched.low, mismatched.previousClose], ['none', null, null, null, null]);
        const matching = reconcileHeaderMetrics({ quote: { ...undated, currency: 'GBX' }, history, chartCurrency: 'GBp' });
        assert.deepEqual([matching.source, matching.open, matching.sessionDate, matching.previousClose, matching.previousDate], ['chart', 2010, '2026-10-08', 1700, '2026-10-07']);
        const dated = reconcileHeaderMetrics({ quote: { ...undated, metricsSession: '2026-10-09', previousCloseDate: '2026-10-08' }, history, chartCurrency: 'GBp' });
        assert.deepEqual([dated.source, dated.open, dated.sessionDate, dated.previousClose, dated.previousDate], ['quote', 20, '2026-10-09', 18, '2026-10-08']);
    });
});
