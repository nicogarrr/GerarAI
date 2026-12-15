/**
 * Lectura del monitor de watchlist sin perder la lista al refrescar.
 *
 * El backend acepta 60 tickers por petición: pedir 55-120 de golpe dejaba
 * fuera los que pasaban del corte y la cabecera los contaba «sin
 * valoración» (N/D fabricado). Se trocea y se fusiona.
 *
 * Último bueno: un fallo transitorio en el refresco automático (cada
 * minuto) convertía la lista en «no disponible» y la valoración en 0/55,
 * como si se hubiera borrado. Se conserva la última lectura buena unos
 * minutos y se sirve DECLARADA como anterior (stale), nunca como vigente.
 */

export const MONITOR_CHUNK_SIZE = 60;
export const LAST_GOOD_TTL_MS = 10 * 60_000;

/** Símbolos normalizados, sin duplicados y en lotes del tamaño del backend. */
export function chunkSymbols(symbols: readonly string[], size: number = MONITOR_CHUNK_SIZE): string[][] {
    const wanted = [...new Set(symbols.map((s) => s.trim().toUpperCase()).filter(Boolean))];
    const chunks: string[][] = [];
    for (let i = 0; i < wanted.length; i += size) chunks.push(wanted.slice(i, i + size));
    return chunks;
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
