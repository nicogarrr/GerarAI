/**
 * Columnas configurables de la watchlist: qué métricas se ven en la
 * tabla/tarjetas. La elección se guarda en este navegador
 * (localStorage) y viaja en la URL (`?cols=price,pe`) para que las
 * vistas guardadas y los enlaces compartidos la conserven. Sin
 * elección, se ven todas: el comportamiento de siempre.
 */
export const WATCHLIST_COLUMNS = [
    'price', 'fairValue', 'change', 'ret1m', 'ret1y',
    'range52w', 'marketCap', 'pe', 'analyst', 'earnings',
] as const;

export type WatchlistColumn = (typeof WATCHLIST_COLUMNS)[number];

export const WATCHLIST_COLUMNS_STORAGE_KEY = 'gerarai:watchlist-columns';

/** Sanea una lista cruda (URL o storage): solo columnas conocidas, sin duplicados y en orden canónico. */
export function parseWatchlistColumns(raw: unknown): WatchlistColumn[] | null {
    const values = Array.isArray(raw) ? raw : typeof raw === 'string' ? raw.split(',') : [];
    const picked = new Set(values.map((v) => String(v).trim()));
    const columns = WATCHLIST_COLUMNS.filter((column) => picked.has(column));
    // Vacío o todo desconocido = sin elección (todas visibles), nunca
    // una tabla sin métricas por un enlace manipulado.
    return columns.length > 0 ? [...columns] : null;
}

export function serializeWatchlistColumns(columns: ReadonlyArray<WatchlistColumn>): string {
    return WATCHLIST_COLUMNS.filter((column) => columns.includes(column)).join(',');
}

/** CSS que oculta las columnas no elegidas dentro de la tabla de seguimiento. */
export function watchlistColumnsCss(visible: ReadonlyArray<WatchlistColumn>): string {
    const hidden = WATCHLIST_COLUMNS.filter((column) => !visible.includes(column));
    if (hidden.length === 0) return '';
    const selectors = hidden.map((column) => `#watchlist-detalles [data-col="${column}"]`).join(',');
    return `${selectors}{display:none!important}`;
}

/** Cookie de continuidad (legible también en servidor si hiciera falta):
 * respaldo de localStorage para que la elección sobreviva a ordenar/paginar
 * incluso con el storage no disponible. Un año, SameSite=Lax. */
export const WATCHLIST_COLUMNS_COOKIE = 'gerarai-watchlist-cols';

export function writeWatchlistColumnsCookie(columns: WatchlistColumn[] | null): void {
    try {
        const value = columns ? encodeURIComponent(serializeWatchlistColumns(columns)) : '';
        document.cookie = `${WATCHLIST_COLUMNS_COOKIE}=${value}; path=/; max-age=${columns ? 31536000 : 0}; samesite=lax`;
    } catch { /* sin cookies: localStorage y la URL conservan la elección */ }
}

export function readWatchlistColumnsCookie(): WatchlistColumn[] | null {
    try {
        const match = document.cookie.match(new RegExp(`(?:^|; )${WATCHLIST_COLUMNS_COOKIE}=([^;]*)`));
        return match && match[1] ? parseWatchlistColumns(decodeURIComponent(match[1])) : null;
    } catch { /* storage/cookies no disponibles */
        return null;
    }
}
