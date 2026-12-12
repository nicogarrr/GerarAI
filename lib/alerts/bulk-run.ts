/**
 * Ejecución de una acción en lote sobre alertas (pausar/eliminar).
 *
 * Antes el bucle abortaba en el primer fallo: las ya hechas seguían
 * visibles (sin recarga), no se decía cuántas se habían hecho y el
 * «Reintentar» repetía el lote entero (A15 flujos F-7). Aquí cada
 * elemento se intenta, el progreso se anuncia y el resultado separa
 * hechas de fallidas para reintentar solo las fallidas.
 */
export type BulkRunResult<T> = {
    done: T[];
    failed: T[];
    firstError: unknown;
};

export async function runBulk<T>(
    targets: readonly T[],
    action: (target: T) => Promise<unknown>,
    options: {
        onProgress?: (done: number, total: number) => void;
        /** Errores que no son un fallo del elemento (p. ej. redirect de Next): se relanzan. */
        shouldRethrow?: (error: unknown) => boolean;
    } = {},
): Promise<BulkRunResult<T>> {
    const done: T[] = [];
    const failed: T[] = [];
    let firstError: unknown = null;
    let processed = 0;
    for (const target of targets) {
        try {
            await action(target);
            done.push(target);
        } catch (error) {
            if (options.shouldRethrow?.(error)) throw error;
            if (firstError === null) firstError = error;
            failed.push(target);
        }
        processed += 1;
        options.onProgress?.(processed, targets.length);
    }
    return { done, failed, firstError };
}
