import assert from 'node:assert/strict';
import { test } from 'node:test';
// @ts-expect-error Node strip-types requires explicit extension.
import { corporateActionsHeaderCounts, countPendingCorporateActions, dedupeCorporateActions, isHistoricalCorporateAction, sortCorporateActions } from '../lib/research/corporate-actions-list.ts';

test('split duplicado: una fila por evento, manda la aplicada', () => {
    const pending = { id: 1, ticker: 'AAA', action_type: 'split', effective_date: '2026-06-01', ratio: 4, applied: false };
    const applied = { id: 2, ticker: 'aaa', action_type: 'split', effective_date: '2026-06-01', ratio: 4, applied: true };
    const other = { id: 3, ticker: 'BBB', action_type: 'split', effective_date: '2026-06-01', ratio: 4, applied: false };
    const out = dedupeCorporateActions([pending, applied, other]);
    assert.deepEqual(out.map((row) => row.id), [2, 3]);
});

test('mismo ticker y fecha con ratio distinto no es duplicado', () => {
    const rows = [
        { id: 1, ticker: 'AAA', action_type: 'split', effective_date: '2026-06-01', ratio: 4 },
        { id: 2, ticker: 'AAA', action_type: 'split', effective_date: '2026-06-01', ratio: 2 },
        { id: 3, ticker: 'AAA', action_type: 'spin_off', effective_date: '2026-06-01' },
        { id: 4, ticker: 'AAA', action_type: 'spin_off', effective_date: '2026-06-01' },
    ];
    assert.equal(dedupeCorporateActions(rows).length, 4);
});

test('dividendo duplicado por importe y divisa se deduplica', () => {
    const rows = [
        { ticker: 'AAA', action_type: 'dividend', effective_date: '2026-06-01', amount_per_share: 0.5, currency: 'USD' },
        { ticker: 'AAA', action_type: 'dividend', effective_date: '2026-06-01', amount_per_share: 0.5, currency: 'USD' },
        { ticker: 'AAA', action_type: 'dividend', effective_date: '2026-06-01', amount_per_share: 0.5, currency: 'EUR' },
    ];
    assert.equal(dedupeCorporateActions(rows).length, 2);
});

test('histórico solo si no está aplicado', () => {
    assert.equal(isHistoricalCorporateAction({ historical: true, applied: false }), true);
    assert.equal(isHistoricalCorporateAction({ historical: true, applied: true }), false);
    assert.equal(isHistoricalCorporateAction({ historical: false }), false);
});

test('misma empresa en dos bolsas y fecha con hora: un solo evento', () => {
    const rows = [
        { id: 1, ticker: 'BN', action_type: 'split', effective_date: '2026-06-01', ratio: 2 },
        { id: 2, ticker: 'BN.TO', action_type: 'split', effective_date: '2026-06-01T00:00:00Z', ratio: 2 },
    ];
    assert.equal(dedupeCorporateActions(rows).length, 1);
});

test('orden: lo próximo primero, lo pasado después descendente', () => {
    const rows = [
        { id: 1, effective_date: '2026-01-01' },
        { id: 2, effective_date: '2026-12-20' },
        { id: 3, effective_date: '2026-12-16' },
        { id: 4, effective_date: '2026-06-01' },
    ];
    assert.deepEqual(sortCorporateActions(rows, '2026-12-15').map((row) => row.id), [3, 2, 4, 1]);
});

test('pendientes de aplicar: ni dividendos, ni históricos, ni ajenos, ni aplicados', () => {
    const rows = [
        { action_type: 'split', in_portfolio: true },
        { action_type: 'dividend', in_portfolio: true },
        { action_type: 'split', in_portfolio: true, historical: true },
        { action_type: 'split', in_portfolio: false },
        { action_type: 'split', in_portfolio: true, applied: true },
    ];
    assert.equal(countPendingCorporateActions(rows), 1);
});

test('cabecera cuadra con la tabla: 13 en cartera, 1 visible y 12 históricos', () => {
    const rows = [
        { ticker: 'AAA', in_portfolio: true, historical: false },
        ...Array.from({ length: 12 }, () => ({ ticker: 'AAA', in_portfolio: true, historical: true, applied: false })),
        { ticker: 'BBB', in_portfolio: false, historical: true, applied: false },
        { ticker: 'CCC', no_position: true },
    ];
    assert.deepEqual(corporateActionsHeaderCounts(rows), { visible: 1, historicalHidden: 12, total: 15 });
    assert.deepEqual(corporateActionsHeaderCounts(rows, 'AAA'), { visible: 1, historicalHidden: 12, total: 15 });
    assert.deepEqual(corporateActionsHeaderCounts(rows, 'CCC'), { visible: 1, historicalHidden: 0, total: 15 });
});
