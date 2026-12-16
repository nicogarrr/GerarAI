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

it('la presión corta no abandona la cola: espera el Retry-After y re-lee solo lo no despachado', async () => {
    // Frío 16-dic-2026: 43 lotes lean, un 503 del limitador a mitad dejaba
    // 636 empresas sin despachar (parcial 1.500/2.136, Valorables 400*)
    // aunque la presión durara 2 s. La ronda de recuperación completa.
    const tickers = ['A', 'B', 'C', 'D', 'E', 'F'];
    let finishB: (r: { snapshots: { B: number } }) => void = () => {};
    let finishC: (r: { snapshots: { C: number } }) => void = () => {};
    let pressured = true;
    const load = vi.fn(async ([ticker]: string[]): Promise<{ snapshots: Record<string, number> }> => {
        if (ticker === 'A' && pressured) throw { statusCode: 503, cause: { retryAfterSeconds: 2 } };
        if (ticker === 'B') return new Promise(resolve => { finishB = resolve; });
        if (ticker === 'C') return new Promise(resolve => { finishC = resolve; });
        return { snapshots: { [ticker]: ticker.charCodeAt(0) } };
    });
    const waits: number[] = [];
    const result = readSnapshotBatches(tickers, 1, fetchInBatches, load, norm, {
        sleep: async (ms) => { waits.push(ms); pressured = false; },
    });
    await Promise.resolve();
    finishB({ snapshots: { B: 2 } });
    finishC({ snapshots: { C: 3 } });
    const settled = await result;
    expect(settled.unreadable.size).toBe(0);
    expect(settled.pressure).toBeNull();
    expect(Object.keys(settled.snapshots).sort()).toEqual(tickers);
    // Solo se re-leyó lo que la presión dejó sin leer (A rechazado + D/E/F
    // nunca despachados); B/C en vuelo se conservaron sin repetir.
    expect(load.mock.calls.map(([batch]) => batch[0])).toEqual(['A', 'B', 'C', 'A', 'D', 'E', 'F']);
    expect(waits).toEqual([2_000]);
});

it('presión persistente: rondas acotadas y parcial declarado con su presión', async () => {
    const load = vi.fn(async (): Promise<{ snapshots: Record<string, number> }> => {
        throw { statusCode: 503, cause: { retryAfterSeconds: 2 } };
    });
    const waits: number[] = [];
    const result = await readSnapshotBatches(['A', 'B'], 1, fetchInBatches, load, norm, {
        sleep: async (ms) => { waits.push(ms); },
    });
    expect(result.unreadable).toEqual(new Set(['A', 'B']));
    expect(result.pressure?.status).toBe(503);
    // Ronda inicial + 2 de recuperación, nunca un bucle sin fin.
    expect(waits).toEqual([2_000, 2_000]);
    expect(load.mock.calls.length).toBeLessThanOrEqual(6);
});

it('Retry-After largo o ausente: no se espera en el render, parcial accionable', async () => {
    const longWait = vi.fn(async (): Promise<{ snapshots: Record<string, number> }> => {
        throw { statusCode: 429, cause: { retryAfterSeconds: 60 } };
    });
    const waits: number[] = [];
    const result = await readSnapshotBatches(['A'], 1, fetchInBatches, longWait, norm, {
        sleep: async (ms) => { waits.push(ms); },
    });
    expect(result.unreadable).toEqual(new Set(['A']));
    expect(result.pressure?.status).toBe(429);
    expect(waits).toEqual([]);
    expect(longWait).toHaveBeenCalledTimes(1);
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

    it('ante presión (503 con Retry-After) no se parte: se re-lee entero tras la espera', async () => {
        let pressured = true;
        const load = vi.fn(async (batch: string[]) => {
            if (pressured) throw { statusCode: 503, cause: { retryAfterSeconds: 2 } };
            return okBatch(batch);
        });
        const result = await readSnapshotBatches(many, 50, fetchInBatches, load, norm, {
            sleep: async () => { pressured = false; },
        });
        // Nunca mitades de 25 ante presión: lote entero, una ronda más.
        expect(load.mock.calls.map(([batch]) => batch.length)).toEqual([50, 50]);
        expect(result.unreadable.size).toBe(0);
        expect(result.pressure).toBeNull();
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
