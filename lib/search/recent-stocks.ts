/**
 * Recientes y prioridad del buscador global: lo tuyo primero.
 *
 * Antes la paleta abría siempre con las populares del proveedor y un
 * resultado en tu cartera/seguimiento competía en igualdad con cualquier
 * homónimo («SAN» podía quedar tras listados que no te importan). Aquí:
 * - recientes: últimas fichas abiertas desde el buscador, en localStorage
 *   del propio navegador (sin servidor, sin inventar: solo lo que el
 *   usuario abrió de verdad);
 * - impulso: cartera > seguimiento > favorito > reciente, estable dentro de cada
 *   grupo y sin desplazar nunca el ticker exacto tecleado (Enter debe
 *   seguir abriendo lo escrito).
 */

import { searchRelevanceRank } from './relevance';

export type RecentStock = {
    symbol: string;
    name: string;
    exchange: string;
    type: string;
};

export const RECENT_STOCKS_KEY = 'gerarai:search-recents:v1';
export const RECENT_STOCKS_MAX = 8;

function cleanSymbol(symbol: unknown): string {
    return typeof symbol === 'string' ? symbol.trim().toUpperCase() : '';
}

export function parseRecentStocks(raw: string | null): RecentStock[] {
    if (!raw) return [];
    try {
        const parsed: unknown = JSON.parse(raw);
        if (!Array.isArray(parsed)) return [];
        const seen = new Set<string>();
        const out: RecentStock[] = [];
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
            if (out.length >= RECENT_STOCKS_MAX) break;
        }
        return out;
    } catch {
        return [];
    }
}

export function addRecentStock(
    list: readonly RecentStock[],
    stock: RecentStock,
): RecentStock[] {
    const symbol = cleanSymbol(stock.symbol);
    if (!symbol) return [...list];
    return [
        { ...stock, symbol },
        ...list.filter((row) => cleanSymbol(row.symbol) !== symbol),
    ].slice(0, RECENT_STOCKS_MAX);
}

type StorageLike = Pick<Storage, 'getItem' | 'setItem'> & { removeItem?: Storage['removeItem'] };

function defaultStorage(): StorageLike | null {
    try {
        return typeof window === 'undefined' ? null : window.localStorage;
    } catch {
        return null;
    }
}

export function loadRecentStocks(storage: StorageLike | null = defaultStorage()): RecentStock[] {
    try {
        return parseRecentStocks(storage?.getItem(RECENT_STOCKS_KEY) ?? null);
    } catch {
        return [];
    }
}

export function saveRecentStock(
    stock: RecentStock,
    storage: StorageLike | null = defaultStorage(),
): RecentStock[] {
    const next = addRecentStock(loadRecentStocks(storage), stock);
    try {
        storage?.setItem(RECENT_STOCKS_KEY, JSON.stringify(next));
    } catch {
        // Almacenamiento lleno o bloqueado: los recientes son una ayuda,
        // nunca un motivo para romper la navegación.
    }
    announceRecentsChanged();
    return next;
}

function announceRecentsChanged(): void {
    // Mismo evento que saved-stocks: la sincronización con la cuenta
    // escucha un solo canal para favoritos, recientes y comparador.
    if (typeof window !== 'undefined') {
        window.dispatchEvent(new Event('gerarai:saved-stocks'));
    }
}

export function replaceRecentStocks(
    stocks: readonly RecentStock[],
    storage: StorageLike | null = defaultStorage(),
): RecentStock[] {
    const seen = new Set<string>();
    const list: RecentStock[] = [];
    for (const stock of stocks) {
        const symbol = cleanSymbol(stock.symbol);
        if (!symbol || seen.has(symbol)) continue;
        seen.add(symbol);
        list.push({ ...stock, symbol });
        if (list.length >= RECENT_STOCKS_MAX) break;
    }
    try {
        storage?.setItem(RECENT_STOCKS_KEY, JSON.stringify(list));
    } catch {
        // Igual que al guardar: nunca rompe la navegación.
    }
    announceRecentsChanged();
    return list;
}

export function clearRecentStocks(storage: StorageLike | null = defaultStorage()): RecentStock[] {
    try {
        storage?.removeItem?.(RECENT_STOCKS_KEY);
    } catch {
        // Igual que al guardar: borrar recientes nunca rompe la navegación.
    }
    announceRecentsChanged();
    return [];
}

export type SearchPriority = {
    portfolio: ReadonlySet<string>;
    watchlist: ReadonlySet<string>;
    recents: readonly string[];
    /** Favoritos marcados a mano: tras cartera/seguimiento, antes que recientes. */
    favorites?: readonly string[];
};

function priorityRank(symbol: string, priority: SearchPriority): number {
    const sym = cleanSymbol(symbol);
    if (priority.portfolio.has(sym)) return 0;
    if (priority.watchlist.has(sym)) return 1;
    if (priority.favorites?.some((fav) => cleanSymbol(fav) === sym)) return 2;
    if (priority.recents.some((recent) => cleanSymbol(recent) === sym)) return 3;
    return 4;
}

/**
 * Reordena resultados poniendo lo tuyo primero SIN pisar la relevancia:
 * antes cualquier valor en cartera/seguimiento/recientes saltaba por
 * delante de la empresa cuyo nombre es lo tecleado («microsoft» podía
 * abrir con un homónimo tuyo que solo contenía el término de pasada, y
 * Enter lo abría). Ahora manda el nivel de relevancia textual y lo tuyo
 * desempata dentro del mismo nivel; el ticker exacto tecleado conserva el
 * primer puesto (regla Enter) y el resto es estable.
 */
export function boostPriorityStocks<T extends { symbol: string; name?: string }>(
    stocks: readonly T[],
    query: string,
    priority: SearchPriority,
): T[] {
    return stocks
        .map((stock, index) => ({
            stock,
            index,
            relevance: searchRelevanceRank(stock.symbol, stock.name, query),
            rank: priorityRank(stock.symbol, priority),
        }))
        .sort((a, b) => a.relevance - b.relevance || a.rank - b.rank || a.index - b.index)
        .map(({ stock }) => stock);
}

/**
 * Restaura la capitalización del ticker dentro del nombre ya formateado.
 * formatCompanyName title-casea nombres todo-en-mayúsculas («AAPL INC» →
 * «Aapl Inc», «NVDA CORPORATION» → «Nvda Corporation») y en Recientes eso
 * rompía el ticker cuando el nombre guardado lo llevaba dentro, no solo
 * cuando el nombre era el símbolo a secas. Se restaura el símbolo completo
 * y su base sin sufijo de bolsa («ITX» en «Itx.mc» / «ITX.MC») como token
 * entero, sin tocar palabras que solo lo contienen («Sanofi» no es «SAN»).
 */
export function restoreTickerCaseInName(name: string, symbol: string): string {
    const ticker = cleanSymbol(symbol);
    if (!name || !ticker) return name;
    if (name.trim().toUpperCase() === ticker) return ticker;
    const base = ticker.split(/[.-]/)[0];
    const escapeRegExp = (value: string) => value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    let out = name.replace(
        new RegExp(`(?<![A-Za-z0-9])${escapeRegExp(ticker)}(?![A-Za-z0-9])`, 'gi'),
        ticker,
    );
    if (base && base !== ticker) {
        out = out.replace(
            new RegExp(`(?<![A-Za-z0-9])${escapeRegExp(base)}(?![A-Za-z0-9])`, 'gi'),
            base,
        );
    }
    return out;
}
