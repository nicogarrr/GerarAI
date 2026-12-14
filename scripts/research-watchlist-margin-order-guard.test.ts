/**
 * Móvil 14-dic-2026: /research pintaba márgenes imposibles (CRWV/AMD
 * -776 %) porque el índice no aplicaba la banda 0,2x-5x de #8902/#8934, y
 * Watchlist abría con filas «sin datos» pese a tener valoradas detrás.
 *
 * Ejecución: node --experimental-strip-types --test scripts/research-watchlist-margin-order-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
// @ts-expect-error TS5097: la extensión .ts explícita la exige node --experimental-strip-types en runtime
import { researchIndexMargin } from '../lib/research/index-metrics.ts';
// @ts-expect-error TS5097
import { partitionWatchlistByData } from '../lib/watchlist/sort-rows.ts';

const snapshot = (margin: number, status = 'verified') => ({
    latest_thesis: { margin_of_safety: margin, margin_of_safety_status: status },
    valuation_summary: {},
});

describe('researchIndexMargin', () => {
    it('extremo fuera de banda no se publica', () => {
        assert.equal(researchIndexMargin(snapshot(-7.76) as never), null);
        assert.equal(researchIndexMargin(snapshot(0.96) as never), null);
    });
    it('dentro de banda se publica; bajo -100 % el display se acota', () => {
        const aapl = researchIndexMargin(snapshot(-0.716) as never);
        assert.equal(aapl?.displayValue, -0.716);
        assert.equal(aapl?.capped, false);
        const capped = researchIndexMargin(snapshot(-2.5) as never);
        assert.equal(capped?.value, -2.5);
        assert.equal(capped?.displayValue, -1);
        assert.equal(capped?.capped, true);
    });
    it('la tarjeta pinta displayValue acotado, no el valor crudo', () => {
        const page = readFileSync('app/(root)/research/page.tsx', 'utf8');
        assert.match(page, /margin\.displayValue/);
        assert.doesNotMatch(page, /formatPercent\(margin\.value/);
    });
});

describe('partitionWatchlistByData', () => {
    it('con datos primero, sin datos al final, orden relativo estable', () => {
        const rows = [{ id: 'a', v: null }, { id: 'b', v: 1 }, { id: 'c', v: null }, { id: 'd', v: 2 }];
        assert.deepEqual(
            partitionWatchlistByData(rows, (r) => r.v !== null).map((r) => r.id),
            ['b', 'd', 'a', 'c'],
        );
    });
    it('objetivos de analistas con presupuesto móvil (no 15-16 s)', () => {
        assert.match(readFileSync('lib/market/analyst-targets-fetch.ts', 'utf8'), /ANALYST_TARGETS_BATCH_TIMEOUT_MS = 8_000/);
        assert.match(readFileSync('components/common/AnalystTargetLine.tsx', 'utf8'), /ANALYST_TARGETS_UI_TIMEOUT_MS = 9_000/);
    });
    it('cierre datado sin variación no se tira (precio N/D falso)', () => {
        const dated = readFileSync('lib/market/dated-change.ts', 'utf8');
        assert.doesNotMatch(dated, /if \(item\.change_pct === null/);
    });
});
