import { afterEach, describe, expect, it, vi } from 'vitest';

import { batchedSymbol, resetBatchedSymbolsForTests } from '@/lib/cache/batch-symbols';

afterEach(() => {
    resetBatchedSymbolsForTests();
    vi.useRealTimers();
});

describe('batchedSymbol', () => {
    it('agrupa N claves de la misma ventana en UNA llamada batch', async () => {
        vi.useFakeTimers();
        const fetchBatch = vi.fn(async (keys: string[]) =>
            Object.fromEntries(keys.map((k) => [k, `v-${k}`])),
        );
        const promises = ['AMZN', 'SPCX', 'GOOGL', 'AMZN'].map((s) => batchedSymbol('t', s, fetchBatch));
        await vi.advanceTimersByTimeAsync(100);
        const values = await Promise.all(promises);
        expect(fetchBatch).toHaveBeenCalledTimes(1);
        expect(fetchBatch).toHaveBeenCalledWith(['AMZN', 'SPCX', 'GOOGL']);
        expect(values).toEqual(['v-AMZN', 'v-SPCX', 'v-GOOGL', 'v-AMZN']);
    });

    it('devuelve null para claves ausentes del mapa', async () => {
        vi.useFakeTimers();
        const fetchBatch = vi.fn(async () => ({ AMZN: 'v' }));
        const p = batchedSymbol<string, string>('t2', 'SPCX', fetchBatch);
        await vi.advanceTimersByTimeAsync(100);
        await expect(p).resolves.toBeNull();
    });

    it('propaga el error del batch a todas las filas en espera', async () => {
        vi.useFakeTimers();
        const fetchBatch = vi.fn(async () => {
            throw new Error('backend caído');
        });
        const p1 = batchedSymbol('t3', 'AMZN', fetchBatch);
        const p2 = batchedSymbol('t3', 'SPCX', fetchBatch);
        const guard1 = expect(p1).rejects.toThrow('backend caído');
        const guard2 = expect(p2).rejects.toThrow('backend caído');
        await vi.advanceTimersByTimeAsync(100);
        await guard1;
        await guard2;
    });

    it('dos ventanas separadas producen dos llamadas batch', async () => {
        vi.useFakeTimers();
        const fetchBatch = vi.fn(async (keys: string[]) =>
            Object.fromEntries(keys.map((k) => [k, k])),
        );
        const p1 = batchedSymbol('t4', 'AMZN', fetchBatch);
        await vi.advanceTimersByTimeAsync(100);
        await p1;
        const p2 = batchedSymbol('t4', 'SPCX', fetchBatch);
        await vi.advanceTimersByTimeAsync(100);
        await p2;
        expect(fetchBatch).toHaveBeenCalledTimes(2);
    });

    it('con maxKeysPerBatch trocea la ráfaga y cada grupo resuelve por su cuenta', async () => {
        // Watchlist de 56: un solo grupo retenía las filas cacheadas
        // hasta el presupuesto de la más lenta. El grupo rápido pinta
        // sin esperar al lento.
        vi.useFakeTimers();
        let releaseSlow: ((map: Record<string, string>) => void) | undefined;
        const fetchBatch = vi.fn((keys: string[]) => keys.includes('SLOW')
            ? new Promise<Record<string, string>>((resolve) => { releaseSlow = resolve; })
            : Promise.resolve(Object.fromEntries(keys.map((k) => [k, `v-${k}`]))));
        const fast = batchedSymbol('t5', 'FAST', fetchBatch, 2);
        const slow = batchedSymbol('t5', 'SLOW', fetchBatch, 2);
        const third = batchedSymbol('t5', 'THIRD', fetchBatch, 2);
        await vi.advanceTimersByTimeAsync(100);
        expect(fetchBatch).toHaveBeenCalledTimes(2);
        expect(fetchBatch).toHaveBeenCalledWith(['FAST', 'SLOW']);
        expect(fetchBatch).toHaveBeenCalledWith(['THIRD']);
        // THIRD (grupo propio) ya resolvió aunque SLOW sigue en vuelo.
        await expect(third).resolves.toBe('v-THIRD');
        releaseSlow?.({ FAST: 'v-FAST', SLOW: 'v-SLOW' });
        await expect(fast).resolves.toBe('v-FAST');
        await expect(slow).resolves.toBe('v-SLOW');
    });

    it('un grupo que falla solo rechaza sus filas, no el resto de la ráfaga', async () => {
        vi.useFakeTimers();
        const fetchBatch = vi.fn(async (keys: string[]) => {
            if (keys.includes('BAD')) throw new Error('grupo caído');
            return Object.fromEntries(keys.map((k) => [k, `v-${k}`]));
        });
        const bad = batchedSymbol('t6', 'BAD', fetchBatch, 1);
        const good = batchedSymbol('t6', 'GOOD', fetchBatch, 1);
        const guard = expect(bad).rejects.toThrow('grupo caído');
        await vi.advanceTimersByTimeAsync(100);
        await guard;
        await expect(good).resolves.toBe('v-GOOD');
    });
});
