import { describe, expect, it, vi } from 'vitest';

import { drainLibraryBackfill, type BackfillBatchResult } from '@/lib/knowledge/backfill-loop';

function batches(results: BackfillBatchResult[]) {
    let index = 0;
    return vi.fn(async () => results[Math.min(index++, results.length - 1)]);
}

describe('drainLibraryBackfill', () => {
    it('una pulsación drena varios lotes hasta vaciar el backlog', async () => {
        const run = batches([
            { ok: true, chunksIndexed: 300, chunksMissingAfter: 900 },
            { ok: true, chunksIndexed: 300, chunksMissingAfter: 600 },
            { ok: true, chunksIndexed: 300, chunksMissingAfter: 300 },
            { ok: true, chunksIndexed: 300, chunksMissingAfter: 0 },
        ]);
        const progress: Array<[number, number]> = [];
        const result = await drainLibraryBackfill(run, (indexed, remaining) => progress.push([indexed, remaining]));
        expect(run).toHaveBeenCalledTimes(4);
        expect(result).toEqual({ ok: true, chunksIndexed: 1200, chunksMissingAfter: 0, batches: 4, failedDocuments: 0 });
        expect(progress.at(-1)).toEqual([1200, 0]);
    });

    it('un lote sin progreso para: quedan solo documentos que fallan', async () => {
        const run = batches([
            { ok: true, chunksIndexed: 280, chunksMissingAfter: 40 },
            { ok: true, chunksIndexed: 0, chunksMissingAfter: 40 },
        ]);
        const result = await drainLibraryBackfill(run);
        expect(run).toHaveBeenCalledTimes(2);
        expect(result.chunksMissingAfter).toBe(40);
    });

    it('sin progreso en el primer lote no reintenta', async () => {
        const run = batches([{ ok: true, chunksIndexed: 0, chunksMissingAfter: 3194 }]);
        const result = await drainLibraryBackfill(run);
        expect(run).toHaveBeenCalledTimes(1);
        expect(result.chunksMissingAfter).toBe(3194);
    });

    it('un error a mitad conserva lo ya indexado y no sigue', async () => {
        const run = batches([
            { ok: true, chunksIndexed: 300, chunksMissingAfter: 600 },
            { ok: false },
        ]);
        const result = await drainLibraryBackfill(run);
        expect(result).toEqual({ ok: false, chunksIndexed: 300, chunksMissingAfter: 600, batches: 1, failedDocuments: 0 });
    });

    it('los que fallan se apartan y los de detrás sí se intentan', async () => {
        // Diez documentos que siempre fallan llenaban cada lote y el
        // drenaje paraba con 0 indexados sin llegar al resto.
        const seen: string[][] = [];
        const results: BackfillBatchResult[] = [
            { ok: true, chunksIndexed: 0, chunksMissingAfter: 100, failedIds: ['knowledge:1', 'knowledge:2'] },
            { ok: true, chunksIndexed: 60, chunksMissingAfter: 40, failedIds: [] },
            { ok: true, chunksIndexed: 0, chunksMissingAfter: 40, failedIds: [] },
        ];
        let index = 0;
        const result = await drainLibraryBackfill(async (excludeIds) => {
            seen.push(excludeIds);
            return results[Math.min(index++, results.length - 1)];
        });
        expect(seen[0]).toEqual([]);
        expect(seen[1]).toEqual(['knowledge:1', 'knowledge:2']);
        expect(result.chunksIndexed).toBe(60);
        expect(result.failedDocuments).toBe(2);
        expect(result.batches).toBe(3);
    });

    it('un lote vivo ajeno se espera sondeando, no para el drenaje', async () => {
        // El backend no cancela el lote de una pulsación que agotó su
        // presupuesto en el cliente: la siguiente pulsación recibía
        // alreadyRunning y el bucle lo leía como «sin progreso».
        const run = batches([
            { ok: true, chunksIndexed: 0, chunksMissingAfter: 900, alreadyRunning: true },
            { ok: true, chunksIndexed: 0, chunksMissingAfter: 600, alreadyRunning: true },
            { ok: true, chunksIndexed: 300, chunksMissingAfter: 300 },
            { ok: true, chunksIndexed: 300, chunksMissingAfter: 0 },
        ]);
        const sleeps: number[] = [];
        const result = await drainLibraryBackfill(
            run, undefined, 25, async (ms) => { sleeps.push(ms); },
        );
        expect(run).toHaveBeenCalledTimes(4);
        expect(sleeps).toHaveLength(2);
        expect(result).toEqual({ ok: true, chunksIndexed: 600, chunksMissingAfter: 0, batches: 2, failedDocuments: 0 });
    });

    it('si el lote ajeno nunca termina, devuelve los pendientes sin colgarse', async () => {
        const run = batches([
            { ok: true, chunksIndexed: 0, chunksMissingAfter: 900, alreadyRunning: true },
        ]);
        const result = await drainLibraryBackfill(run, undefined, 25, async () => {});
        expect(result.ok).toBe(true);
        expect(result.chunksMissingAfter).toBe(900);
        expect(result.batches).toBe(0);
        expect(run.mock.calls.length).toBeGreaterThan(1);
    });

    it('respeta el tope de lotes', async () => {
        let remaining = 10_000;
        const run = vi.fn(async (): Promise<BackfillBatchResult> => {
            remaining -= 300;
            return { ok: true, chunksIndexed: 300, chunksMissingAfter: remaining };
        });
        const result = await drainLibraryBackfill(run, undefined, 3);
        expect(run).toHaveBeenCalledTimes(3);
        expect(result.batches).toBe(3);
    });
});
