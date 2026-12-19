/**
 * Referencia de "ultima visita" por empresa, solo en este navegador.
 *
 * - `localStorage` guarda cuando entraste por ultima vez.
 * - `sessionStorage` congela la referencia durante la sesion: recargar la
 *   pagina no borra el diff que aun no has leido.
 * Funcion pura sobre un `Storage` inyectado para poder probarla sin navegador.
 */
export interface StorageLike {
    getItem(key: string): string | null;
    setItem(key: string, value: string): void;
}

export const LAST_VISIT_KEY_PREFIX = 'cavaai:last-visit:';

/** «Desde tu última visita» solo enseña lo reciente: una referencia de
 *  hace meses convertía el banner en un volcado histórico. La ventana
 *  es la misma que el decaimiento de alertas (>30 días ya no es
 *  accionable) y la aplica también el backend (company_changes_service). */
export const VISIT_CHANGES_WINDOW_MS = 30 * 24 * 60 * 60 * 1000;

/** Referencia utilizable: ni futura ni anterior a la ventana reciente. */
export function recentVisitBaseline(baseline: string | null, now: Date): string | null {
    if (!baseline) return null;
    const at = Date.parse(baseline);
    if (!Number.isFinite(at) || at > now.getTime()) return null;
    const floor = now.getTime() - VISIT_CHANGES_WINDOW_MS;
    return at < floor ? new Date(floor).toISOString() : baseline;
}

const tickerKey = (ticker: string) => ticker.toUpperCase();

/** Tickers con una ficha abierta en este navegador (solo lectura local). */
export interface VisitKeyStorage {
    readonly length: number;
    key(index: number): string | null;
}

export function visitedTickers(storage: VisitKeyStorage): string[] {
    const tickers: string[] = [];
    for (let index = 0; index < storage.length; index += 1) {
        const key = storage.key(index);
        if (!key?.startsWith(LAST_VISIT_KEY_PREFIX)) continue;
        const ticker = key.slice(LAST_VISIT_KEY_PREFIX.length);
        if (ticker) tickers.push(ticker);
    }
    return tickers;
}

/** Devuelve la fecha ISO desde la que comparar, o null si es la primera visita. */
export function resolveVisitBaseline(
    local: StorageLike,
    session: StorageLike,
    ticker: string,
    now: Date,
): string | null {
    const sessionKey = `cavaai:visit-baseline:${tickerKey(ticker)}`;
    const frozen = session.getItem(sessionKey);
    let baseline: string | null;
    if (frozen !== null) {
        baseline = frozen === '' ? null : frozen;
    } else {
        const previous = local.getItem(`${LAST_VISIT_KEY_PREFIX}${tickerKey(ticker)}`);
        baseline = previous && !Number.isNaN(Date.parse(previous)) ? previous : null;
        session.setItem(sessionKey, baseline ?? '');
    }
    local.setItem(`${LAST_VISIT_KEY_PREFIX}${tickerKey(ticker)}`, now.toISOString());
    return recentVisitBaseline(baseline, now);
}

/** «Marcar como leído»: la referencia pasa a ahora en este navegador (sin tocar el servidor). */
export function markVisitRead(local: StorageLike, session: StorageLike, ticker: string, now: Date): void {
    const iso = now.toISOString();
    session.setItem(`cavaai:visit-baseline:${tickerKey(ticker)}`, iso);
    local.setItem(`${LAST_VISIT_KEY_PREFIX}${tickerKey(ticker)}`, iso);
}
