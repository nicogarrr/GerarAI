/**
 * Favoritos, recientes y comparador sincronizados con la cuenta (P2.5).
 *
 * Hasta ahora vivían solo en localStorage: cambiar de dispositivo los
 * perdía. La spec compacta `v1|F:AAPL,MSFT|R:NVDA|C:AAPL,MSFT` guarda
 * solo símbolos (sin nombres: se resuelven al pintar o quedan como
 * ticker, nunca se inventa un nombre) en el documento de usuario, como
 * `homeLayout`. Módulo puro: lo validan servidor y cliente igual.
 */
import { COMPARE_STOCKS_MAX, FAVORITE_STOCKS_MAX, type SavedStock } from './saved-stocks';
import { RECENT_STOCKS_MAX, type RecentStock } from './recent-stocks';

export const SAVED_STOCKS_SPEC_MAX = 384;
const SYMBOL = /^[A-Z0-9][A-Z0-9.\-]{0,9}$/;

export interface SavedStocksLists {
    favorites: string[];
    recents: string[];
    compare: string[];
}

function cleanList(values: readonly string[], max: number): string[] {
    const seen = new Set<string>();
    const out: string[] = [];
    for (const value of values) {
        const symbol = typeof value === 'string' ? value.trim().toUpperCase() : '';
        if (!SYMBOL.test(symbol) || seen.has(symbol)) continue;
        seen.add(symbol);
        out.push(symbol);
        if (out.length >= max) break;
    }
    return out;
}

export function serializeSavedStocksSpec(lists: SavedStocksLists): string {
    const f = cleanList(lists.favorites, FAVORITE_STOCKS_MAX).join(',');
    const r = cleanList(lists.recents, RECENT_STOCKS_MAX).join(',');
    const c = cleanList(lists.compare, COMPARE_STOCKS_MAX).join(',');
    return `v1|F:${f}|R:${r}|C:${c}`;
}

/** Spec ilegible -> null (nunca se persiste ni se aplica tal cual). */
export function parseSavedStocksSpec(raw: unknown): SavedStocksLists | null {
    if (typeof raw !== 'string' || raw.length > SAVED_STOCKS_SPEC_MAX) return null;
    const match = /^v1\|F:([^|]*)\|R:([^|]*)\|C:([^|]*)$/.exec(raw.trim());
    if (!match) return null;
    const split = (part: string) => (part === '' ? [] : part.split(','));
    const lists: SavedStocksLists = {
        favorites: cleanList(split(match[1]), FAVORITE_STOCKS_MAX),
        recents: cleanList(split(match[2]), RECENT_STOCKS_MAX),
        compare: cleanList(split(match[3]), COMPARE_STOCKS_MAX),
    };
    // Canónica o nada: si al limpiar cambia, la spec no era de fiar.
    return serializeSavedStocksSpec(lists) === raw.trim() ? lists : null;
}

/**
 * Fusión al abrir en un dispositivo: lo local manda en orden (es lo
 * último que tocaste aquí) y lo de la cuenta completa sin duplicar.
 * Borrar en un dispositivo y abrir otro puede resucitar una marca: es
 * el precio de no guardar tumbas; el borrado sí se empuja al servidor
 * en el acto, así que solo resucita si el otro dispositivo tenía la
 * marca local y aún no había sincronizado.
 */
export function mergeSavedStocksLists(
    local: SavedStocksLists,
    account: SavedStocksLists,
): SavedStocksLists {
    return {
        favorites: cleanList([...local.favorites, ...account.favorites], FAVORITE_STOCKS_MAX),
        recents: cleanList([...local.recents, ...account.recents], RECENT_STOCKS_MAX),
        compare: cleanList([...local.compare, ...account.compare], COMPARE_STOCKS_MAX),
    };
}

/** Símbolos de la cuenta -> filas pintables, conservando nombre local si existe. */
export function stocksFromSymbols(
    symbols: readonly string[],
    known: readonly SavedStock[],
): SavedStock[] {
    const bySymbol = new Map(known.map((row) => [row.symbol.toUpperCase(), row]));
    return symbols.map((symbol) => bySymbol.get(symbol) ?? {
        symbol, name: symbol, exchange: '', type: 'Common Stock',
    });
}

export function symbolsOf(rows: readonly (SavedStock | RecentStock)[]): string[] {
    return rows.map((row) => row.symbol);
}
