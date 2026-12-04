/**
 * Caché negativa de TTL corto para lecturas externas que devolvieron «sin dato».
 *
 * `cachedFetch` no cachea null a propósito (no fijar un fallo transitorio todo
 * el TTL positivo). Efecto colateral: cada carga en frío de la watchlist
 * reintentaba Finnhub + respaldo Yahoo (hasta 5 s) por cada símbolo sin
 * cotización, contra la cuota compartida del plan free (~36 lecturas por
 * carga). Aquí el miss se recuerda solo unos segundos: acota el martilleo sin
 * esconder datos (pasado el TTL se vuelve a pedir) y NUNCA guarda un valor.
 *
 * Es memoria del proceso; el reloj es inyectable para tests.
 */

export type NegativeCache = {
    /** true si hay un miss vigente para la clave (no se debe volver a pedir aún). */
    has(key: string): boolean;
    /** Recuerda un miss durante el TTL. */
    mark(key: string): void;
    /** Olvida el miss (p. ej. cuando llegó un dato). */
    clear(key: string): void;
    readonly size: number;
};

export function createNegativeCache(
    ttlMs: number,
    maxEntries = 500,
    now: () => number = Date.now,
): NegativeCache {
    const misses = new Map<string, number>();
    return {
        has(key) {
            const expiresAt = misses.get(key);
            if (expiresAt === undefined) return false;
            if (now() >= expiresAt) {
                misses.delete(key);
                return false;
            }
            return true;
        },
        mark(key) {
            if (ttlMs <= 0) return;
            if (misses.size >= maxEntries && !misses.has(key)) {
                // Tope de memoria: primero se purgan los caducados; si sigue
                // lleno, se descarta el más antiguo (Map conserva el orden).
                const t = now();
                for (const [k, exp] of misses) if (t >= exp) misses.delete(k);
                if (misses.size >= maxEntries) {
                    const oldest = misses.keys().next().value;
                    if (oldest !== undefined) misses.delete(oldest);
                }
            }
            misses.delete(key);
            misses.set(key, now() + ttlMs);
        },
        clear(key) {
            misses.delete(key);
        },
        get size() {
            return misses.size;
        },
    };
}
