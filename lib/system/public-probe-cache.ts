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
    // El TTL corre desde que la sonda TERMINA, no desde que arranca (A15):
    // la sonda de readiness tiene timeout de 5 s, igual que el TTL, asi que
    // con el backend en apuros la entrada expiraba con la sonda aun en vuelo
    // y la siguiente peticion lanzaba una segunda sonda en paralelo contra
    // el backend que se intentaba proteger: el coalescing fallaba justo
    // cuando hacia falta. Mientras esta en vuelo, la entrada no expira.
    const entry: CacheEntry = {
        expiresAt: Number.POSITIVE_INFINITY,
        result: (async () => probe())(),
    };
    cache.set(key, entry);
    void entry.result.then(
        () => {
            entry.expiresAt = Date.now() + ttlMs;
        },
        () => {
            // Un rechazo no se cachea: las sondas actuales capturan sus
            // errores y devuelven 502/503 cacheables, pero si una futura
            // sonda rechazara, cachear el rechazo dejaria la ruta rota
            // durante todo el TTL sin volver a sondear.
            if (cache.get(key) === entry) cache.delete(key);
        },
    );
    return entry.result;
}

/** Solo para tests: cada caso parte sin caché de la sonda anterior. */
export function resetPublicProbeCacheForTests(): void {
    cache.clear();
}
