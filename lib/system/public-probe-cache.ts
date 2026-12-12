/**
 * Anti-amplificación de las sondas públicas (A14): /api/readiness,
 * /api/backend-status y /api/health/data-sources son anónimas y cada una
 * dispara trabajo real en el backend (readiness sondea BD, Redis, Qdrant,
 * object storage, pool y LLM en paralelo). Sin límite, un cliente anónimo
 * puede martillearlas y convertir la sonda que mide la presión del pool
 * en una fuente de presión del pool: no hay rate limit en el frontend ni
 * en estas rutas.
 *
 * Aquí se coalescen las peticiones concurrentes y se cachea el resultado
 * unos segundos por proceso: el backend recibe como máximo una sonda por
 * ventana y ruta, venga de quien venga. El precio es que un monitor ve el
 * estado con hasta TTL de retraso (5 s), irrelevante frente a la cadencia
 * de cualquier monitor y al poll de 60 s de la banda de mantenimiento.
 * También se cachean los fallos (502/503): con el backend caído, martillear
 * la sonda no debe martillear al backend que intenta recuperarse.
 *
 * Límite conocido: la caché es por proceso; con N instancias del frontend
 * el backend recibe como máximo N sondas por ventana. Un rate limit por IP
 * en Caddy sería el complemento en el borde, no un sustituto: esto acota
 * el trabajo total aunque las IPs roten.
 */

export type PublicProbeResult = {
    status: number;
    body: Record<string, unknown>;
};

export const PUBLIC_PROBE_TTL_MS = 5_000;

type CacheEntry = {
    expiresAt: number;
    result: Promise<PublicProbeResult>;
};

const cache = new Map<string, CacheEntry>();

export function cachedPublicProbe(
    key: string,
    probe: () => Promise<PublicProbeResult>,
    ttlMs: number = PUBLIC_PROBE_TTL_MS,
): Promise<PublicProbeResult> {
    const now = Date.now();
    const hit = cache.get(key);
    if (hit && hit.expiresAt > now) return hit.result;
    const result = probe();
    cache.set(key, { expiresAt: now + ttlMs, result });
    return result;
}

/** Solo para tests: cada caso parte sin caché de la sonda anterior. */
export function resetPublicProbeCacheForTests(): void {
    cache.clear();
}
