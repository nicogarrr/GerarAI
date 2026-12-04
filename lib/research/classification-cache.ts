import { requestCache, type RequestCache } from '@/lib/cache/requestCache';

/**
 * Cache corta de la clasificación del índice /research (qué empresas con tesis
 * son «valorables»). Sin ella, CADA render pide ~10 lotes pesados de snapshots
 * (5,7-14,9 s medidos en prod, 3-dic-2026) solo para ese contador y su filtro.
 *
 * Declarado: el contador/filtro «valorables» puede ir hasta CLASSIFICATION_TTL_SECONDS
 * desactualizado. Las tarjetas visibles siguen leyendo su snapshot fresco.
 * - Por usuario y por conjunto de tickers: nunca se comparte entre usuarios.
 * - Single-flight: renders simultáneos esperan la misma carga.
 * - Un resultado degradado (algún lote no legible) NO se cachea: el siguiente
 *   render reintenta en vez de fijar el fallo durante el TTL.
 */
export const CLASSIFICATION_TTL_SECONDS = 60;

export function tickersFingerprint(tickers: readonly string[]): string {
    const unique = [...new Set(tickers)].sort();
    const sorted = unique.join(',');
    let hash = 5381;
    for (let index = 0; index < sorted.length; index += 1) {
        hash = ((hash << 5) + hash + sorted.charCodeAt(index)) | 0;
    }
    return `${unique.length}:${(hash >>> 0).toString(36)}`;
}

export async function cachedClassification<T extends { unreadable: ReadonlySet<string> }>(
    userId: string | number,
    tickers: readonly string[],
    load: () => Promise<T>,
    cache: RequestCache = requestCache,
    ttlSeconds: number = CLASSIFICATION_TTL_SECONDS,
): Promise<T> {
    const key = `research-classify:${userId}:${tickersFingerprint(tickers)}`;
    const result = await cache.get(key, load, ttlSeconds);
    // El RequestCache del servidor no se limpia solo: cada clave retiene el objeto completo de
    // snapshots y cambia con el conjunto de tesis. Limpieza oportunista (mismo patron que memoryTTL).
    cache.clearExpired(Math.max(ttlSeconds, 120));
    if (result.unreadable.size > 0) cache.invalidate(key);
    return result;
}
