/**
 * Request deduplication and in-memory caching layer
 * Prevents duplicate API calls and improves app fluidity
 *
 * P5 (seguridad/rendimiento): la caché está ACOTADA (LRU). Las claves
 * incluyen usuario y símbolo (`portfolio:<userId>:positions`,
 * `finnhub:profile:<symbol>`), así que sin tope el Map crecía con cada
 * usuario/ticker nuevo hasta que `clearExpired` pasaba — y una entrada
 * con ventana stale se retiene hasta su `retainUntil` aunque caduque.
 * Es el mismo patrón que ya acotan la caché negativa, la de logos y la
 * de quotes (500); aquí 1.000 porque es la caché general (paneles,
 * clasificación, posiciones) y expulsar de más reintroduciría las
 * cargas que el SWR/precálculo evitan. El tope convierte un crecimiento
 * sin límite en memoria del proceso en expulsión del menos reciente.
 */
export const REQUEST_CACHE_MAX_ENTRIES = 1000;

interface CacheEntry<T> {
    data: T;
    timestamp: number;
    /** Hasta cuándo se retiene la entrada para servirla como stale (SWR). */
    retainUntil: number;
    promise?: Promise<T>;
}

export interface RequestCacheOptions<T> {
    /**
     * Ventana stale-while-revalidate (segundos tras el TTL): dentro de ella
     * se devuelve el dato anterior AL INSTANTE y se refresca en segundo
     * plano (precálculo), en vez de bloquear al primer render tras caducar
     * con la carga completa. Fuera de la ventana se espera como siempre.
     * Solo para lecturas cuya antigüedad ya se declara en la UI o cuyo
     * desfase está documentado (clasificación /research, panel /mercados):
     * nunca para datos de usuario donde servir viejo sería mentir.
     */
    staleSeconds?: number;
    /** El cliente ya conserva su última foto y puede esperar la lectura pendiente. */
    waitForRefresh?: boolean;
    /**
     * Fracción del TTL (0-1) a partir de la cual una lectura fresca dispara
     * el refresco en segundo plano antes de caducar (precálculo proactivo):
     * con 0.8 y TTL 60 s, a los 48 s ya se está recalculando y ningún
     * render llega a ver la entrada caducada si el refresco tarda <12 s.
     */
    refreshAheadRatio?: number;
    /**
     * Si devuelve false el resultado NO se guarda (p. ej. clasificación
     * degradada o payload con forma inválida): en primer plano se devuelve
     * igual al llamador; en refresco de fondo se conserva el stale bueno.
     */
    validate?: (data: T) => boolean;
}

export class RequestCache {
    private cache = new Map<string, CacheEntry<unknown>>();
    private pendingRequests = new Map<string, Promise<unknown>>();
    private readonly maxEntries: number;

    constructor(maxEntries: number = REQUEST_CACHE_MAX_ENTRIES) {
        // Un tope inválido (0, negativo, NaN) no debe desactivar la
        // caché ni dejarla sin límite: se cae al defecto acotado.
        this.maxEntries = Number.isFinite(maxEntries) && maxEntries > 0
            ? Math.floor(maxEntries)
            : REQUEST_CACHE_MAX_ENTRIES;
    }

    /** Entradas retenidas ahora mismo (observabilidad y tests del tope). */
    get size(): number {
        return this.cache.size;
    }

    /** Marca la clave como la más reciente (orden LRU del Map). */
    private touch(key: string, entry: CacheEntry<unknown>): void {
        this.cache.delete(key);
        this.cache.set(key, entry);
    }

    private store(key: string, entry: CacheEntry<unknown>): void {
        this.touch(key, entry);
        while (this.cache.size > this.maxEntries) {
            const oldest = this.cache.keys().next().value;
            if (oldest === undefined) break;
            // Expulsar una entrada con refresco en vuelo es seguro: al
            // llegar, `launch` la reinsertará (y volverá a acotar) solo
            // si su promesa sigue vigente en pendingRequests.
            this.cache.delete(oldest);
        }
    }

    private launch<T>(
        key: string,
        fetcher: () => Promise<T>,
        ttlSeconds: number,
        opts: RequestCacheOptions<T>,
    ): Promise<T> {
        const promise = fetcher()
            .then((data) => {
                // Solo repuebla la caché si esta promesa sigue siendo la
                // vigente para la clave: un invalidate() durante el vuelo
                // borra la entrada de pendingRequests, y sin este guard el
                // .then tardío reintroduciría el dato obsoleto DESPUÉS de
                // la invalidación (race invalidación-repoblación).
                if (this.pendingRequests.get(key) === promise) {
                    this.pendingRequests.delete(key);
                    if (opts.validate?.(data) !== false) {
                        // El TTL corre desde que el dato LLEGA, no desde que
                        // se pidió: una carga de 10 s no debe nacer con el
                        // TTL ya comido en 10 s.
                        const arrivedAt = Date.now();
                        this.store(key, {
                            data,
                            timestamp: arrivedAt,
                            retainUntil: arrivedAt + (ttlSeconds + (opts.staleSeconds ?? 0)) * 1000,
                        });
                    }
                }
                return data;
            })
            .catch((error) => {
                if (this.pendingRequests.get(key) === promise) {
                    this.pendingRequests.delete(key);
                }
                throw error;
            });
        this.pendingRequests.set(key, promise);
        return promise;
    }

    /**
     * Get cached data or execute the fetcher function
     * Deduplicates concurrent requests to the same key
     */
    async get<T>(
        key: string,
        fetcher: () => Promise<T>,
        ttlSeconds: number = 60,
        opts: RequestCacheOptions<T> = {},
    ): Promise<T> {
        const now = Date.now();
        const cached = this.cache.get(key) as CacheEntry<T> | undefined;

        if (cached) {
            const ageMs = now - cached.timestamp;
            if (ageMs < ttlSeconds * 1000) {
                const ratio = opts.refreshAheadRatio;
                if (
                    ratio !== undefined && ratio > 0 && ratio < 1
                    && ageMs >= ttlSeconds * 1000 * ratio
                    && !this.pendingRequests.has(key)
                ) {
                    // Precálculo: se sirve el fresco y el siguiente render
                    // ya encuentra el recalculado. El fallo de fondo no
                    // rompe nada: queda la entrada vigente hasta caducar.
                    void this.launch(key, fetcher, ttlSeconds, opts).catch(() => undefined);
                }
                this.touch(key, cached as CacheEntry<unknown>);
                return cached.data;
            }
            if (!opts.waitForRefresh && opts.staleSeconds && now < cached.retainUntil) {
                // Stale-while-revalidate: respuesta inmediata con el dato
                // anterior y un único refresco de fondo (single-flight vía
                // pendingRequests). Si el refresco falla o degrada, el
                // stale se conserva hasta agotar la ventana.
                if (!this.pendingRequests.has(key)) {
                    void this.launch(key, fetcher, ttlSeconds, opts).catch(() => undefined);
                }
                this.touch(key, cached as CacheEntry<unknown>);
                return cached.data;
            }
        }

        // If there's a pending request, wait for it instead of making a new one
        const pending = this.pendingRequests.get(key);
        if (pending) {
            return pending as Promise<T>;
        }

        return this.launch(key, fetcher, ttlSeconds, opts);
    }

    /**
     * Invalidate cached entry
     */
    invalidate(key: string): void {
        this.cache.delete(key);
        this.pendingRequests.delete(key);
    }

    /** Invalida todas las claves con un prefijo (p. ej. las lecturas de
     *  alertas de un usuario: reglas, muestra, bandeja por página y
     *  campana comparten prefijo y deben caer juntas tras actuar, o la
     *  lista y el badge enseñan totales de lecturas distintas). */
    invalidatePrefix(prefix: string): void {
        for (const key of [...this.cache.keys()]) {
            if (key.startsWith(prefix)) this.cache.delete(key);
        }
        for (const key of [...this.pendingRequests.keys()]) {
            if (key.startsWith(prefix)) this.pendingRequests.delete(key);
        }
    }

    /**
     * Clear all cache
     */
    clear(): void {
        this.cache.clear();
        this.pendingRequests.clear();
    }

    /**
     * Clear expired entries. Una entrada con ventana stale se retiene
     * hasta su retainUntil aunque el ttl de limpieza sea menor: purgarla
     * antes mataría el stale-while-revalidate que la retiene.
     */
    clearExpired(ttlSeconds: number = 300): void {
        const now = Date.now();
        for (const [key, entry] of this.cache.entries()) {
            if ((now - entry.timestamp) >= ttlSeconds * 1000 && now >= entry.retainUntil) {
                this.cache.delete(key);
            }
        }
    }
}

// Singleton instance
export const requestCache = new RequestCache();

// Auto-cleanup every 5 minutes
if (typeof window !== 'undefined') {
    setInterval(() => {
        requestCache.clearExpired();
    }, 5 * 60 * 1000);
}
