/**
 * Drenaje del backlog de fragmentos de Biblioteca.
 *
 * El botón indexaba UN lote por pulsación (backend: 10 documentos /
 * 300 fragmentos): con miles de pendientes hacían falta una docena de
 * clics esperando cada lote. Una pulsación sigue llamando lotes hasta
 * vaciar, con tres frenos: tope de lotes, error de la acción y lote sin
 * progreso (un documento que siempre falla encabeza la cola y repetir
 * lo reintentaría para siempre; lo demás ya habrá avanzado porque cada
 * lote incluye los siguientes documentos).
 */
export type BackfillBatchResult =
    | { ok: true; chunksIndexed: number; chunksMissingAfter: number }
    | { ok: false };

export const MAX_BACKFILL_BATCHES = 25;

export async function drainLibraryBackfill(
    runBatch: () => Promise<BackfillBatchResult>,
    onProgress?: (indexed: number, remaining: number) => void,
    maxBatches: number = MAX_BACKFILL_BATCHES,
): Promise<{ ok: boolean; chunksIndexed: number; chunksMissingAfter: number | null; batches: number }> {
    let indexed = 0;
    let remaining: number | null = null;
    for (let batch = 1; batch <= maxBatches; batch += 1) {
        let result: BackfillBatchResult;
        try {
            result = await runBatch();
        } catch {
            return { ok: false, chunksIndexed: indexed, chunksMissingAfter: remaining, batches: batch - 1 };
        }
        if (!result.ok) {
            return { ok: false, chunksIndexed: indexed, chunksMissingAfter: remaining, batches: batch - 1 };
        }
        indexed += result.chunksIndexed;
        const previous = remaining;
        remaining = result.chunksMissingAfter;
        onProgress?.(indexed, remaining);
        if (remaining <= 0) {
            return { ok: true, chunksIndexed: indexed, chunksMissingAfter: 0, batches: batch };
        }
        // Sin progreso: quedan solo documentos que fallan; seguir no
        // los repara y bloquearía la UI en un bucle de reintentos.
        if (previous !== null && remaining >= previous) {
            return { ok: true, chunksIndexed: indexed, chunksMissingAfter: remaining, batches: batch };
        }
        if (previous === null && result.chunksIndexed === 0) {
            return { ok: true, chunksIndexed: indexed, chunksMissingAfter: remaining, batches: batch };
        }
    }
    return { ok: true, chunksIndexed: indexed, chunksMissingAfter: remaining, batches: maxBatches };
}
