import { afterEach, describe, expect, it, vi } from 'vitest';
import { mergeSnapshotBatches, readSnapshotBatches, recoverVisibleSnapshots, VISIBLE_FALLBACK_BUDGET_MS } from '@/lib/research/load-snapshots';

import { fetchInBatches } from '@/lib/research/snapshots';

const norm = (ticker: string) => ticker.trim().toUpperCase();

describe('mergeSnapshotBatches', () => {
    it('un ticker pedido que no llega ni en snapshots ni en missing es no legible', () => {
        const out = mergeSnapshotBatches(['AAA', 'BBB', 'CCC'], 3, [{ snapshots: { AAA: 1 }, missing: ['CCC'] }], norm);
        expect(Object.keys(out.snapshots)).toEqual(['AAA']);
        expect([...out.unreadable].sort()).toEqual(['BBB', 'CCC']);
    });

    it('lote fallido (null): todos sus tickers no legibles, los demás lotes se conservan', () => {
        const out = mergeSnapshotBatches(['AAA', 'BBB', 'CCC'], 2, [null, { snapshots: { CCC: 3 } }], norm);
        expect([...out.unreadable].sort()).toEqual(['AAA', 'BBB']);
        expect(out.snapshots).toEqual({ CCC: 3 });
    });

    it('normaliza claves y descarta missing vacíos; nada se fabrica', () => {
        const out = mergeSnapshotBatches(['AAA', 'BBB'], 5, [{ snapshots: { aaa: 1 }, missing: [null, undefined, '', ' bbb '] }], norm);
        expect(out.snapshots).toEqual({ AAA: 1 });
        expect([...out.unreadable]).toEqual(['BBB']);
    });

    it('respuesta completa: sin no legibles', () => {
        const out = mergeSnapshotBatches(['AAA', 'BBB'], 5, [{ snapshots: { AAA: 1, BBB: 2 } }], norm);
        expect(out.unreadable.size).toBe(0);
    });

    it('sin tickers: nada', () => {
        expect(mergeSnapshotBatches([], 5, [], norm)).toEqual({ snapshots: {}, unreadable: new Set() });
    });
});

const full = (ticker: string) => ({ company: { ticker } });
const failed = (tickers: string[]) => ({ snapshots: { OK: full('OK') }, unreadable: new Set(tickers) });
afterEach(() => vi.useRealTimers());

describe('visible snapshot fallback', () => {
    it('only restores readable matching tickers; off-page, failures, null and wrong identities remain unreadable', async () => {
        const initial = failed(['A', 'B', 'C', 'D', 'OFF']);
        const read = vi.fn(async (ticker: string) => {
            if (ticker === 'A') return full(' a ');
            if (ticker === 'B') throw new Error('offline');
            return ticker === 'C' ? null : full('OTHER');
        });
        const result = await recoverVisibleSnapshots(initial, ['OK', 'a', 'A', 'B', 'C', 'D'], read);
        expect(read.mock.calls.map(([ticker]) => ticker)).toEqual(['A', 'B', 'C', 'D']);
        expect(result.snapshots).toEqual({ OK: full('OK'), A: full(' a ') });
        expect([...result.unreadable]).toEqual(['B', 'C', 'D', 'OFF']);
        expect(initial.snapshots).toEqual({ OK: full('OK') });
        expect(initial.unreadable.has('A')).toBe(true);
    });

    it('makes at most four reads, at most two concurrently, under one budget', async () => {
        vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'performance'] });
        let active = 0, maximum = 0;
        const read = vi.fn(async (ticker: string, _signal: AbortSignal, remaining: number) => {
            expect(remaining).toBeLessThanOrEqual(VISIBLE_FALLBACK_BUDGET_MS);
            maximum = Math.max(maximum, ++active);
            await new Promise(resolve => setTimeout(resolve, 100));
            active--;
            return full(ticker);
        });
        const tickers = ['A', 'B', 'C', 'D', 'E', 'F'];
        const run = recoverVisibleSnapshots(failed(tickers), tickers, read);
        expect(read).toHaveBeenCalledTimes(2);
        await vi.advanceTimersByTimeAsync(200);
        expect([...(await run).unreadable]).toEqual(['E', 'F']);
        expect(maximum).toBe(2);
        expect(read).toHaveBeenCalledTimes(4);
        expect(read.mock.calls[2]?.[2]).toBeLessThan(read.mock.calls[0]![2]);
    });

    it('stops dispatching on 429 without discarding an in-flight success', async () => {
        let finish: (snapshot: ReturnType<typeof full>) => void = () => {};
        const read = vi.fn(async (ticker: string) => {
            if (ticker === 'A') throw { statusCode: 429 };
            return new Promise<ReturnType<typeof full>>(resolve => { finish = resolve; });
        });
        const tickers = ['A', 'B', 'C', 'D'];
        const run = recoverVisibleSnapshots(failed(tickers), tickers, read);
        await Promise.resolve();
        finish(full('B'));
        expect([...(await run).unreadable]).toEqual(['A', 'C', 'D']);
        expect(read.mock.calls.map(([ticker]) => ticker)).toEqual(['A', 'B']);
    });

    it('aborts at the global deadline, does not wait for a stalled read, and ignores late success', async () => {
        vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'performance'] });
        let finish: (value: ReturnType<typeof full>) => void = () => {};
        const read = vi.fn((_ticker: string, _signal: AbortSignal) => new Promise<ReturnType<typeof full>>(resolve => { finish = resolve; }));
        const tickers = ['A', 'B', 'C'];
        const run = recoverVisibleSnapshots(failed(tickers), tickers, read);
        const signal = read.mock.calls[0]![1];
        expect(read.mock.calls[1]![1]).toBe(signal);
        await vi.advanceTimersByTimeAsync(VISIBLE_FALLBACK_BUDGET_MS);
        const result = await run;
        expect(signal.aborted).toBe(true);
        expect(read).toHaveBeenCalledTimes(2);
        finish(full('B'));
        await Promise.resolve();
        expect([...result.unreadable]).toEqual(tickers);
        expect(result.snapshots).toEqual({ OK: full('OK') });
    });
});

it('preserves successes from already-dispatched batches but does not start queued batches after saturation', async () => {
    const tickers = ['A', 'B', 'C', 'D', 'E', 'F'];
    let finishB: (r: { snapshots: { B: number } }) => void = () => {};
    let finishC: (r: { snapshots: { C: number } }) => void = () => {};
    const load = vi.fn(async ([ticker]: string[]): Promise<{ snapshots: Record<string, number> }> => {
        if (ticker === 'A') throw { statusCode: 503, cause: { retryAfterSeconds: 2 } };
        if (ticker === 'B') return new Promise(resolve => { finishB = resolve; });
        if (ticker === 'C') return new Promise(resolve => { finishC = resolve; });
        throw new Error('unexpected extra read');
    });
    const result = readSnapshotBatches(tickers, 1, fetchInBatches, load, norm);
    await Promise.resolve();
    finishB({ snapshots: { B: 2 } });
    finishC({ snapshots: { C: 3 } });
    expect(await result).toEqual({ snapshots: { B: 2, C: 3 }, unreadable: new Set(['A', 'D', 'E', 'F']), pressure: { status: 503, retryAfter: null, retryAfterSeconds: 2 } });
    expect(load.mock.calls).toEqual([[['A']], [['B']], [['C']]]);
});

describe('reintento en mitades de un lote grande fallido', () => {
    const many = Array.from({ length: 50 }, (_, i) => `T${i}`);
    const okBatch = (batch: string[]) => ({
        snapshots: Object.fromEntries(batch.map((ticker) => [ticker, 1])),
    });

    it('el lote de 50 que agota su presupuesto entra partido en 25+25', async () => {
        const load = vi.fn(async (batch: string[]) => {
            if (batch.length > 25) throw new Error('timeout');
            return okBatch(batch);
        });
        const result = await readSnapshotBatches(many, 50, fetchInBatches, load, norm);
        expect(result.unreadable.size).toBe(0);
        expect(Object.keys(result.snapshots)).toHaveLength(50);
        expect(load.mock.calls.map(([batch]) => batch.length)).toEqual([50, 25, 25]);
    });

    it('si una mitad también falla, solo sus tickers quedan no legibles', async () => {
        const load = vi.fn(async (batch: string[]) => {
            if (batch.length > 25 || batch[0] === 'T25') throw new Error('timeout');
            return okBatch(batch);
        });
        const result = await readSnapshotBatches(many, 50, fetchInBatches, load, norm);
        expect(Object.keys(result.snapshots)).toHaveLength(25);
        expect(result.unreadable.size).toBe(25);
        expect(result.unreadable.has('T49')).toBe(true);
    });

    it('ante presión (503 con Retry-After) no se reintenta partido', async () => {
        const load = vi.fn(async (): Promise<{ snapshots: Record<string, number> }> => {
            throw { statusCode: 503, cause: { retryAfterSeconds: 2 } };
        });
        const result = await readSnapshotBatches(many, 50, fetchInBatches, load, norm);
        expect(load).toHaveBeenCalledTimes(1);
        expect(result.unreadable.size).toBe(50);
        expect(result.pressure?.status).toBe(503);
    });

    it('un lote ya pequeño no se parte', async () => {
        const load = vi.fn(async (): Promise<{ snapshots: Record<string, number> }> => {
            throw new Error('timeout');
        });
        const result = await readSnapshotBatches(many.slice(0, 20), 50, fetchInBatches, load, norm);
        expect(load).toHaveBeenCalledTimes(1);
        expect(result.unreadable.size).toBe(20);
    });
});
