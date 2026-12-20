/**
 * Lectura del monitor de watchlist sin perder la lista al refrescar.
 *
 * El backend acepta 60 tickers por petición, pero pedir 47 de golpe era
 * todo-o-nada: una sola lectura densa (ventanas de precios, valor justo y
 * comparables de las 47) que pasaba del tope del front dejaba valor justo,
 * periodos, rango y resultados de TODA la lista en N/D, y al no haber
 * caché en el backend el cálculo abortado se tiraba y la siguiente carga
 * recomputaba lo mismo hasta volver a agotar el tope. Ahora se trocea en
 * lotes pequeños (una página), con concurrencia acotada para no saturar el
 * threadpool del backend —esa saturación arrastraba también capitalización
 * y PER, que compiten por los mismos hilos— y un lote que falla se reintenta
 * partido en dos mitades: degradación parcial por lote, nunca la tabla
 * entera. Los símbolos van ordenados antes de trocear para que la
 * composición de cada lote (y su clave de caché en el backend) sea estable
 * aunque cambie el orden de la lista.
 *
 * Último bueno: un fallo transitorio en el refresco automático (cada
 * minuto) convertía la lista en «no disponible» y la valoración en 0/55,
 * como si se hubiera borrado. Se conserva la última lectura buena unos
 * minutos y se sirve DECLARADA como anterior (stale), nunca como vigente.
 */

export const MONITOR_CHUNK_SIZE = 12;
/** Lotes del monitor en vuelo a la vez: ni uno (serie lenta) ni todos. */
export const MONITOR_CONCURRENCY = 3;
export const LAST_GOOD_TTL_MS = 10 * 60_000;

/** Símbolos normalizados, sin duplicados y en lotes del tamaño dado. */
export function chunkSymbols(symbols: readonly string[], size: number = MONITOR_CHUNK_SIZE): string[][] {
    const wanted = [...new Set(symbols.map((s) => s.trim().toUpperCase()).filter(Boolean))];
    const chunks: string[][] = [];
    for (let i = 0; i < wanted.length; i += size) chunks.push(wanted.slice(i, i + size));
    return chunks;
}

/**
 * `fn` sobre cada elemento con como mucho `limit` en vuelo, resultados en el
 * orden de entrada. Un rechazo se propaga (el llamante decide por lote).
 */
export async function mapWithConcurrency<T, R>(
    items: readonly T[],
    limit: number,
    fn: (item: T, index: number) => Promise<R>,
): Promise<R[]> {
    const results = new Array<R>(items.length);
    let next = 0;
    const workers = Array.from({ length: Math.max(1, Math.min(limit, items.length)) }, async () => {
        while (next < items.length) {
            const index = next;
            next += 1;
            results[index] = await fn(items[index], index);
        }
    });
    await Promise.all(workers);
    return results;
}

/**
 * Singleflight en proceso: llamadas concurrentes con la misma clave
 * comparten una sola lectura en vuelo en vez de lanzar el mismo monitor
 * varias veces contra el backend. La clave se libera al resolverse (también
 * si rechaza), así que nunca sirve un resultado viejo como vigente.
 */
export class Singleflight<T> {
    private inflight = new Map<string, Promise<T>>();

    run(key: string, fn: () => Promise<T>): Promise<T> {
        const existing = this.inflight.get(key);
        if (existing) return existing;
        const promise = fn().finally(() => {
            if (this.inflight.get(key) === promise) this.inflight.delete(key);
        });
        this.inflight.set(key, promise);
        return promise;
    }
}

/** Almacén acotado de última lectura buena con caducidad. */
export class LastGoodStore<T> {
    private entries = new Map<string, { value: T; at: number }>();

    private readonly maxEntries: number;
    private readonly ttlMs: number;

    constructor(maxEntries: number = 500, ttlMs: number = LAST_GOOD_TTL_MS) {
        this.maxEntries = maxEntries;
        this.ttlMs = ttlMs;
    }

    set(key: string, value: T, now: number = Date.now()): void {
        this.entries.delete(key);
        this.entries.set(key, { value, at: now });
        while (this.entries.size > this.maxEntries) {
            const oldest = this.entries.keys().next().value;
            if (oldest === undefined) break;
            this.entries.delete(oldest);
        }
    }

    get(key: string, now: number = Date.now()): T | null {
        return this.getEntry(key, now)?.value ?? null;
    }

    /** Último bueno CON su fecha: servirlo sin fechar lo hacía pasar por vigente. */
    getEntry(key: string, now: number = Date.now()): { value: T; at: number } | null {
        const entry = this.entries.get(key);
        if (!entry) return null;
        if (now - entry.at > this.ttlMs) {
            this.entries.delete(key);
            return null;
        }
        return entry;
    }

    delete(key: string): void {
        this.entries.delete(key);
    }
}

/**
 * Limitador de concurrencia en proceso para lecturas por símbolo que la
 * página lanza en ráfaga (capitalización/PER de cada fila): como mucho
 * `limit` en vuelo; el resto espera en cola FIFO sin ocupar el backend.
 * Sin tope, 12-56 lecturas simultáneas saturaban el threadpool que
 * también sirve los lotes del monitor y ambas lecturas agotaban su
 * presupuesto a la vez. La cola no cancela: quien abandona su espera
 * (la fila a los 2,8 s) no retira el trabajo, que al llegar su turno
 * calienta la caché del backend para la siguiente carga. Un rechazo se
 * propaga solo a su llamante y libera el hueco igual que un éxito.
 */
export class ConcurrencyLimiter {
    private active = 0;
    private queue: Array<() => void> = [];

    private readonly limit: number;

    constructor(limit: number) {
        this.limit = Math.max(1, Math.floor(limit) || 1);
    }

    async run<T>(fn: () => Promise<T>): Promise<T> {
        if (this.active >= this.limit) {
            // Al despertar, el hueco ya es suyo: quien lo libera lo
            // traspasa sin decrementar, para que un llamante nuevo que
            // llegue entre el aviso y la reanudación no lo ocupe también
            // y se pase del tope.
            await new Promise<void>((resolve) => this.queue.push(resolve));
        } else {
            this.active += 1;
        }
        try {
            return await fn();
        } finally {
            const next = this.queue.shift();
            if (next) next();
            else this.active -= 1;
        }
    }
}
