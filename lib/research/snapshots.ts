/**
 * Carga por lotes con aislamiento de fallos (índice /research).
 * Un lote que falla NO borra los demás: su hueco queda en null y la
 * página marca solo esas tarjetas como no leídas. Lógica testeable en
 * node (sin imports con alias).
 */

/**
 * Lotes simultáneos por defecto. El índice pedía TODOS a la vez (con 374-526
 * empresas con tesis son 8-11 llamadas pesadas de snapshots por render, y cada
 * render del índice o prefetch RSC las repite): saturaba hilos/pool del
 * backend y los lotes superaban el timeout del front (8 s). Con tope, los
 * lotes salen en oleadas.
 */
export const DEFAULT_BATCH_CONCURRENCY = 3;

/**
 * Trocea `items` en lotes de `batchSize` y resuelve cada lote con
 * `fetchBatch`, como mucho `concurrency` a la vez. Devuelve un resultado por
 * lote, en orden: el valor del lote o null si ese lote falló (los demás se
 * conservan).
 */
export async function fetchInBatches<T>(
    items: readonly string[],
    batchSize: number,
    fetchBatch: (batch: string[]) => Promise<T>,
    concurrency: number = DEFAULT_BATCH_CONCURRENCY,
): Promise<Array<T | null>> {
    if (batchSize < 1) throw new Error('batchSize debe ser >= 1');
    if (!(concurrency >= 1)) throw new Error('concurrency debe ser >= 1');
    const batches: string[][] = [];
    for (let index = 0; index < items.length; index += batchSize) {
        batches.push(items.slice(index, index + batchSize));
    }
    const results: Array<T | null> = new Array(batches.length).fill(null);
    let next = 0;
    const worker = async (): Promise<void> => {
        while (next < batches.length) {
            const index = next;
            next += 1;
            results[index] = await fetchBatch(batches[index]).catch(() => null);
        }
    };
    const workers = Math.min(Math.floor(concurrency), batches.length);
    await Promise.all(Array.from({ length: workers }, () => worker()));
    return results;
}
