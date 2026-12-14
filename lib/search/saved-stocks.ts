/**
 * Favoritos y bandeja del comparador del buscador global: lo que el
 * usuario marca a mano, persistente en su navegador y sincronizado
 * con su cuenta (saved-stocks-sync).
 *
 * Recientes (recent-stocks) ya cubría «lo último que abrí»; faltaban las
 * dos marcas deliberadas: favorito (estrella, para volver siempre) y
 * comparador (hasta 4 empresas que sobreviven a navegar, recargar y
 * cerrar la paleta, hasta abrir /comparador). Sin servidor y sin
 * inventar: solo símbolos que el usuario tocó de verdad. Un cambio en
 * cualquier superficie (paleta, bandeja, comparador, otra pestaña) se
 * anuncia con un evento propio + el evento `storage` del navegador,
 * para que todas las vistas lean la misma lista sin recargar.
 */
import type { RecentStock } from './recent-stocks';

export type SavedStock = RecentStock;

export const FAVORITE_STOCKS_KEY = 'gerarai:search-favorites:v1';
export const COMPARE_STOCKS_KEY = 'gerarai:compare-tray:v1';
export const FAVORITE_STOCKS_MAX = 12;
export const COMPARE_STOCKS_MAX = 4;
export const SAVED_STOCKS_EVENT = 'gerarai:saved-stocks';

function cleanSymbol(symbol: unknown): string {
    return typeof symbol === 'string' ? symbol.trim().toUpperCase() : '';
}

export function parseSavedStocks(raw: string | null, max: number): SavedStock[] {
    if (!raw) return [];
    try {
        const parsed: unknown = JSON.parse(raw);
        if (!Array.isArray(parsed)) return [];
        const seen = new Set<string>();
        const out: SavedStock[] = [];
        for (const item of parsed) {
            if (!item || typeof item !== 'object') continue;
            const row = item as Record<string, unknown>;
            const symbol = cleanSymbol(row.symbol);
            if (!symbol || seen.has(symbol)) continue;
            seen.add(symbol);
            out.push({
                symbol,
                name: typeof row.name === 'string' && row.name ? row.name : symbol,
                exchange: typeof row.exchange === 'string' ? row.exchange : '',
                type: typeof row.type === 'string' && row.type ? row.type : 'Common Stock',
            });
            if (out.length >= max) break;
        }
        return out;
    } catch {
        return [];
    }
}

/**
 * Marca o desmarca. Al marcar, la empresa entra delante (lo último que
 * elegiste es lo primero que ves) y la lista se acota; en el comparador
 * el tope es duro: si ya hay 4 y entra una quinta, sale la más antigua
 * de la bandeja (nunca se rechaza el gesto en silencio dejando la
 * estrella/balanza sin efecto visible).
 */
export function toggleSavedStock(
    list: readonly SavedStock[],
    stock: SavedStock,
    max: number,
): SavedStock[] {
    const symbol = cleanSymbol(stock.symbol);
    if (!symbol) return [...list];
    if (list.some((row) => cleanSymbol(row.symbol) === symbol)) {
        return list.filter((row) => cleanSymbol(row.symbol) !== symbol);
    }
    return [{ ...stock, symbol }, ...list].slice(0, max);
}

export function removeSavedStock(list: readonly SavedStock[], symbol: string): SavedStock[] {
    const clean = cleanSymbol(symbol);
    return list.filter((row) => cleanSymbol(row.symbol) !== clean);
}

type StorageLike = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;

function defaultStorage(): StorageLike | null {
    try {
        return typeof window === 'undefined' ? null : window.localStorage;
    } catch {
        return null;
    }
}

function load(key: string, max: number, storage: StorageLike | null): SavedStock[] {
    try {
        return parseSavedStocks(storage?.getItem(key) ?? null, max);
    } catch {
        return [];
    }
}

function save(key: string, list: SavedStock[], storage: StorageLike | null): SavedStock[] {
    try {
        if (list.length === 0) storage?.removeItem(key);
        else storage?.setItem(key, JSON.stringify(list));
    } catch {
        // Almacenamiento lleno o bloqueado: favoritos y comparador son una
        // ayuda, nunca un motivo para romper la navegación.
    }
    if (typeof window !== 'undefined') {
        window.dispatchEvent(new Event(SAVED_STOCKS_EVENT));
    }
    return list;
}

export function loadFavoriteStocks(storage: StorageLike | null = defaultStorage()): SavedStock[] {
    return load(FAVORITE_STOCKS_KEY, FAVORITE_STOCKS_MAX, storage);
}

export function toggleFavoriteStock(
    stock: SavedStock,
    storage: StorageLike | null = defaultStorage(),
): SavedStock[] {
    return save(
        FAVORITE_STOCKS_KEY,
        toggleSavedStock(loadFavoriteStocks(storage), stock, FAVORITE_STOCKS_MAX),
        storage,
    );
}

export function loadCompareStocks(storage: StorageLike | null = defaultStorage()): SavedStock[] {
    return load(COMPARE_STOCKS_KEY, COMPARE_STOCKS_MAX, storage);
}

export function toggleCompareStock(
    stock: SavedStock,
    storage: StorageLike | null = defaultStorage(),
): SavedStock[] {
    return save(
        COMPARE_STOCKS_KEY,
        toggleSavedStock(loadCompareStocks(storage), stock, COMPARE_STOCKS_MAX),
        storage,
    );
}

export function removeCompareStock(
    symbol: string,
    storage: StorageLike | null = defaultStorage(),
): SavedStock[] {
    return save(COMPARE_STOCKS_KEY, removeSavedStock(loadCompareStocks(storage), symbol), storage);
}

export function clearCompareStocks(storage: StorageLike | null = defaultStorage()): SavedStock[] {
    return save(COMPARE_STOCKS_KEY, [], storage);
}

/** Sustituye favoritos enteros (fusión con la cuenta al sincronizar). */
export function replaceFavoriteStocks(
    stocks: readonly SavedStock[],
    storage: StorageLike | null = defaultStorage(),
): SavedStock[] {
    const seen = new Set<string>();
    const list: SavedStock[] = [];
    for (const stock of stocks) {
        const symbol = cleanSymbol(stock.symbol);
        if (!symbol || seen.has(symbol)) continue;
        seen.add(symbol);
        list.push({ ...stock, symbol });
        if (list.length >= FAVORITE_STOCKS_MAX) break;
    }
    return save(FAVORITE_STOCKS_KEY, list, storage);
}

/** Sustituye la bandeja (deep-link /comparador?symbols=…): mismo tope y dedup. */
export function saveCompareStocks(
    stocks: readonly SavedStock[],
    storage: StorageLike | null = defaultStorage(),
): SavedStock[] {
    const seen = new Set<string>();
    const list: SavedStock[] = [];
    for (const stock of stocks) {
        const symbol = cleanSymbol(stock.symbol);
        if (!symbol || seen.has(symbol)) continue;
        seen.add(symbol);
        list.push({ ...stock, symbol });
        if (list.length >= COMPARE_STOCKS_MAX) break;
    }
    return save(COMPARE_STOCKS_KEY, list, storage);
}

/**
 * Suscripción única para bandeja/paleta/comparador: cambios de esta
 * pestaña (evento propio) y de otras (storage). Devuelve el unsubscribe.
 */
export function subscribeSavedStocks(onChange: () => void): () => void {
    if (typeof window === 'undefined') return () => {};
    const onStorage = (event: StorageEvent) => {
        if (event.key === FAVORITE_STOCKS_KEY || event.key === COMPARE_STOCKS_KEY) onChange();
    };
    window.addEventListener(SAVED_STOCKS_EVENT, onChange);
    window.addEventListener('storage', onStorage);
    return () => {
        window.removeEventListener(SAVED_STOCKS_EVENT, onChange);
        window.removeEventListener('storage', onStorage);
    };
}
