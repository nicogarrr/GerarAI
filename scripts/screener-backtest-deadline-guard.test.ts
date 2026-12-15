import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

test('screener backtest times out before its Next route deadline without retrying', () => {
    const layout = readFileSync(new URL('../app/(root)/layout.tsx', import.meta.url), 'utf8');
    const action = readFileSync(new URL('../lib/actions/screener-backtest.actions.ts', import.meta.url), 'utf8');
    const maxDuration = Number(layout.match(/export const maxDuration\s*=\s*(\d+)/)?.[1]);
    const timeout = Number(action.match(/timeoutMs:\s*([\d_]+)/)?.[1]?.replaceAll('_', ''));
    assert.ok(Number.isFinite(maxDuration) && Number.isFinite(timeout) && timeout > 0);
    assert.ok(timeout <= maxDuration * 1000 - 5000, 'leave at least 5 s to report the error');
    assert.match(action, /retryOnTimeout:\s*false/);
});
