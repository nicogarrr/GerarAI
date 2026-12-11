/**
 * Guard del helper de lotes del índice /research: un lote fallido queda
 * aislado (null en su posición) y no degrada los demás.
 */
import assert from 'node:assert/strict';
import test from 'node:test';

// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
import { DEFAULT_BATCH_CONCURRENCY, fetchInBatches } from '../lib/research/snapshots.ts';

test('trocea en lotes del tamaño pedido y conserva el orden', async () => {
    const seen: string[][] = [];
    const result = await fetchInBatches(['A', 'B', 'C', 'D', 'E'], 2, async (batch) => {
        seen.push(batch);
        return batch.join('');
    });
    assert.deepEqual(seen, [['A', 'B'], ['C', 'D'], ['E']]);
    assert.deepEqual(result, ['AB', 'CD', 'E']);
});

test('un lote fallido queda aislado y no borra los demás', async () => {
    const result = await fetchInBatches(['A', 'B', 'C', 'D', 'E'], 2, async (batch) => {
        if (batch.includes('C')) throw new Error('backend intermitente');
        return batch.join('');
    });
    assert.deepEqual(result, ['AB', null, 'E']);
});

test('con todos los lotes fallidos devuelve todos null (sin lanzar)', async () => {
    const result = await fetchInBatches(['A', 'B'], 1, async () => {
        throw new Error('caído');
    });
    assert.deepEqual(result, [null, null]);
});

test('entrada vacía no llama al fetcher', async () => {
    let calls = 0;
    const result = await fetchInBatches([], 50, async () => {
        calls += 1;
        return 'x';
    });
    assert.deepEqual(result, []);
    assert.equal(calls, 0);
});

test('nunca hay más lotes en vuelo que la concurrencia pedida y se conserva el orden', async () => {
    let inFlight = 0;
    let peak = 0;
    const items = Array.from({ length: 10 }, (_, i) => `T${i}`);
    const result = await fetchInBatches(items, 1, async (batch) => {
        inFlight += 1;
        peak = Math.max(peak, inFlight);
        await new Promise((resolve) => setTimeout(resolve, 5 - Number(batch[0].slice(1)) % 5));
        inFlight -= 1;
        return batch[0];
    }, 3);
    assert.equal(peak, 3);
    assert.deepEqual(result, items);
});

test('por defecto el tope es DEFAULT_BATCH_CONCURRENCY (3), no todos a la vez', async () => {
    let inFlight = 0;
    let peak = 0;
    await fetchInBatches(Array.from({ length: 12 }, (_, i) => `T${i}`), 1, async () => {
        inFlight += 1;
        peak = Math.max(peak, inFlight);
        await new Promise((resolve) => setTimeout(resolve, 2));
        inFlight -= 1;
        return 'x';
    });
    assert.equal(peak, DEFAULT_BATCH_CONCURRENCY);
    assert.equal(DEFAULT_BATCH_CONCURRENCY, 3);
});

test('un lote fallido en medio de las oleadas no frena a los siguientes', async () => {
    const result = await fetchInBatches(['A', 'B', 'C', 'D', 'E', 'F'], 1, async (batch) => {
        if (batch[0] === 'B') throw new Error('x');
        return batch[0];
    }, 2);
    assert.deepEqual(result, ['A', null, 'C', 'D', 'E', 'F']);
});

test('concurrencia inválida es error; mayor que los lotes no crea hilos de más', async () => {
    await assert.rejects(fetchInBatches(['A'], 1, async () => 'x', 0), /concurrency/);
    let calls = 0;
    const result = await fetchInBatches(['A', 'B'], 1, async (b) => { calls += 1; return b[0]; }, 50);
    assert.deepEqual(result, ['A', 'B']);
    assert.equal(calls, 2);
});

test('getResearchCompanySnapshots no reintenta el timeout del lote pesado', async () => {
    const { readFileSync } = await import('node:fs');
    const source = readFileSync(new URL('../lib/actions/research.actions.ts', import.meta.url), 'utf8');
    const start = source.indexOf('export async function getResearchCompanySnapshots');
    const end = source.indexOf('type CalculatedMetricsResponse', start);
    assert.ok(start > 0 && end > start);
    const body = source.slice(start, end);
    assert.match(body, /\/api\/companies\/snapshots\?tickers=/);
    assert.match(body, /retryOnTimeout:\s*false/);
    assert.match(body, /retryOnRateLimit:\s*false/);
});
