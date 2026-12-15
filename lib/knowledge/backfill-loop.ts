/**
 * Drenaje del backlog de fragmentos de Biblioteca.
 *
 * El botón indexaba UN lote por pulsación (backend: 10 documentos /
 * 300 fragmentos): con miles de pendientes hacían falta una docena de
 * clics esperando cada lote. Una pulsación sigue llamando lotes hasta
 * vaciar, con tres frenos: tope de lotes, error de la acción y lote sin
 * progreso ni fallos nuevos.
 *
 * Un documento que siempre falla encabeza la cola (el backend ordena por
 * pendientes): sin apartarlo, diez así llenaban cada lote y los de
 * detrás no se intentaban nunca, y el drenaje paraba en el primer lote
 * con 0 indexados. Los ids que fallan se acumulan y se pasan como
 * excluidos al siguiente lote; el freno de «sin progreso» solo para
 * cuando un lote no indexa nada Y no aparta ningún documento nuevo
 * (ya solo quedan los excluidos).
 */
export type BackfillBatchResult =
    | { ok: true; chunksIndexed: number; chunksMissingAfter: number; failedIds?: string[] }
    | { ok: false };

export const MAX_BACKFILL_BATCHES = 25;

export async function drainLibraryBackfill(
    runBatch: (excludeIds: string[]) => Promise<BackfillBatchResult>,
    onProgress?: (indexed: number, remaining: number) => void,
    maxBatches: number = MAX_BACKFILL_BATCHES,
): Promise<{ ok: boolean; chunksIndexed: number; chunksMissingAfter: number | null; batches: number; failedDocuments: number }> {
    let indexed = 0;
    let remaining: number | null = null;
    const failed = new Set<string>();
    for (let batch = 1; batch <= maxBatches; batch += 1) {
        let result: BackfillBatchResult;
        try {
            result = await runBatch([...failed]);
        } catch {
            return { ok: false, chunksIndexed: indexed, chunksMissingAfter: remaining, batches: batch - 1, failedDocuments: failed.size };
        }
        if (!result.ok) {
            return { ok: false, chunksIndexed: indexed, chunksMissingAfter: remaining, batches: batch - 1, failedDocuments: failed.size };
        }
        indexed += result.chunksIndexed;
        remaining = result.chunksMissingAfter;
        const failedBefore = failed.size;
        for (const id of result.failedIds ?? []) failed.add(id);
        onProgress?.(indexed, remaining);
        if (remaining <= 0) {
            return { ok: true, chunksIndexed: indexed, chunksMissingAfter: 0, batches: batch, failedDocuments: failed.size };
        }
        // Sin progreso y sin apartar a nadie nuevo: quedan solo los ya
        // excluidos; seguir reintentaría lo mismo.
        if (result.chunksIndexed === 0 && failed.size === failedBefore) {
            return { ok: true, chunksIndexed: indexed, chunksMissingAfter: remaining, batches: batch, failedDocuments: failed.size };
        }
    }
    return { ok: true, chunksIndexed: indexed, chunksMissingAfter: remaining, batches: maxBatches, failedDocuments: failed.size };
}
