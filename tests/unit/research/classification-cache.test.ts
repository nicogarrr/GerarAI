import { describe, expect, it, vi } from 'vitest';
import { RequestCache } from '@/lib/cache/requestCache';
import { CLASSIFICATION_TTL_SECONDS, cachedClassification, tickersFingerprint } from '@/lib/research/classification-cache';

const ok = () => ({ snapshots: { A: 1 }, unreadable: new Set<string>() });
const degraded = () => ({ snapshots: {}, unreadable: new Set<string>(['A']) });

describe('cachedClassification', () => {
    it('segunda llamada del mismo usuario y tickers no vuelve a cargar', async () => {
        const cache = new RequestCache();
        const load = vi.fn(async () => ok());
        await cachedClassification(1, ['A', 'B'], load, cache);
        await cachedClassification(1, ['B', 'A'], load, cache);
        expect(load).toHaveBeenCalledTimes(1);
    });
    it('no comparte entre usuarios', async () => {
        const cache = new RequestCache();
        const load = vi.fn(async () => ok());
        await cachedClassification(1, ['A'], load, cache);
        await cachedClassification(2, ['A'], load, cache);
        expect(load).toHaveBeenCalledTimes(2);
    });
    it('otro conjunto de tickers recarga', async () => {
        const cache = new RequestCache();
        const load = vi.fn(async () => ok());
        await cachedClassification(1, ['A'], load, cache);
        await cachedClassification(1, ['A', 'C'], load, cache);
        expect(load).toHaveBeenCalledTimes(2);
    });
    it('single-flight: renders simultaneos comparten la carga', async () => {
        const cache = new RequestCache();
        const load = vi.fn(async () => ok());
        await Promise.all([cachedClassification(1, ['A'], load, cache), cachedClassification(1, ['A'], load, cache)]);
        expect(load).toHaveBeenCalledTimes(1);
    });
    it('un resultado degradado no se cachea', async () => {
        const cache = new RequestCache();
        const load = vi.fn(async () => degraded());
        const first = await cachedClassification(1, ['A'], load, cache);
        await cachedClassification(1, ['A'], load, cache);
        expect(first.unreadable.has('A')).toBe(true);
        expect(load).toHaveBeenCalledTimes(2);
    });
    it('caduca tras el TTL', async () => {
        vi.useFakeTimers();
        try {
            const cache = new RequestCache();
            const load = vi.fn(async () => ok());
            await cachedClassification(1, ['A'], load, cache, 60);
            vi.advanceTimersByTime(47_000);
            await cachedClassification(1, ['A'], load, cache, 60);
            expect(load).toHaveBeenCalledTimes(1);
            // Precálculo: pasado el 80% del TTL (48 s) una lectura dispara
            // el recálculo en fondo sin bloquear; al llegar el TTL ya está
            // recalculado y no hay una tercera carga.
            vi.advanceTimersByTime(12_000);
            await cachedClassification(1, ['A'], load, cache, 60);
            expect(load).toHaveBeenCalledTimes(2);
            await vi.advanceTimersByTimeAsync(0);
            vi.advanceTimersByTime(2_000);
            await cachedClassification(1, ['A'], load, cache, 60);
            expect(load).toHaveBeenCalledTimes(2);
        } finally {
            vi.useRealTimers();
        }
    });
    it('usa la cache global por defecto y propaga el fallo del loader', async () => {
        await expect(cachedClassification('default-user', ['Z'], async () => { throw new Error('boom'); })).rejects.toThrow('boom');
    });
    it('huella: vacia, orden-independiente y distinta con otro conjunto', () => {
        expect(tickersFingerprint([])).toMatch(/^0:/);
        expect(tickersFingerprint(['A', 'B', 'A'])).toBe(tickersFingerprint(['B', 'A']));
        expect(tickersFingerprint(['A'])).not.toBe(tickersFingerprint(['B']));
    });
});

describe('limpieza y constantes', () => {
    it('el TTL por defecto es 60 s', () => {
        expect(CLASSIFICATION_TTL_SECONDS).toBe(60);
    });
    it('purga entradas agotada su ventana stale y conserva las vigentes', async () => {
        vi.useFakeTimers();
        try {
            const cache = new RequestCache();
            const load = vi.fn(async () => ok());
            await cachedClassification(1, ['OLD'], load, cache);
            // Dentro de la ventana stale (TTL 60 + 600) la entrada se retiene
            // para servirla al instante mientras se recalcula: no se purga.
            vi.advanceTimersByTime(121_000);
            await cachedClassification(2, ['NEW'], load, cache);
            const internal = (cache as unknown as { cache: Map<string, unknown> }).cache;
            expect(internal.size).toBe(2);
            // Agotada la ventana stale, la limpieza oportunista sí purga.
            vi.advanceTimersByTime(600_000);
            await cachedClassification(2, ['NEW'], load, cache);
            expect(internal.size).toBe(1);
        } finally {
            vi.useRealTimers();
        }
    });
    it('caducada: sirve la clasificación anterior al instante y recalcula en fondo (SWR)', async () => {
        vi.useFakeTimers();
        try {
            const cache = new RequestCache();
            type Classification = { snapshots: Record<string, number>; unreadable: Set<string> };
            let resolveRefresh!: (value: Classification) => void;
            const load = vi.fn<() => Promise<Classification>>()
                .mockResolvedValueOnce({ snapshots: { A: 1 }, unreadable: new Set<string>() })
                .mockReturnValueOnce(new Promise<Classification>((resolve) => { resolveRefresh = resolve; }));
            const first = await cachedClassification(1, ['A'], load, cache, 60);
            expect(first.snapshots).toEqual({ A: 1 });
            vi.advanceTimersByTime(61_000);
            // No bloquea los 5,7-14,9 s del recálculo: anterior al instante.
            const stale = await cachedClassification(1, ['A'], load, cache, 60);
            expect(stale.snapshots).toEqual({ A: 1 });
            expect(load).toHaveBeenCalledTimes(2);
            resolveRefresh({ snapshots: { A: 2 }, unreadable: new Set<string>() });
            await vi.advanceTimersByTimeAsync(0);
            const fresh = await cachedClassification(1, ['A'], load, cache, 60);
            expect(fresh.snapshots).toEqual({ A: 2 });
            expect(load).toHaveBeenCalledTimes(2);
        } finally {
            vi.useRealTimers();
        }
    });
});
