/**
 * Sincronización favoritos/recientes/comparador con la cuenta (P2.5).
 *
 * Vive en la bandeja del shell (montada en todo el área autenticada):
 * al montar baja la spec de la cuenta, fusiona con lo local y sube el
 * resultado; cada cambio local posterior (evento de saved/recent) se
 * empuja con debounce. Todo fallo degrada a solo-local en silencio.
 */
import { getSavedStocksSpec, updateSavedStocksSpec } from '@/lib/actions/saved-stocks.actions';
import { clearRecentStocks, loadRecentStocks, replaceRecentStocks } from './recent-stocks';
import {
    loadCompareStocks,
    loadFavoriteStocks,
    replaceFavoriteStocks,
    saveCompareStocks,
    subscribeSavedStocks,
} from './saved-stocks';
import {
    mergeSavedStocksLists,
    parseSavedStocksSpec,
    serializeSavedStocksSpec,
    stocksFromSymbols,
    symbolsOf,
    type SavedStocksLists,
} from './saved-stocks-spec';

function localLists(): SavedStocksLists {
    return {
        favorites: symbolsOf(loadFavoriteStocks()),
        recents: symbolsOf(loadRecentStocks()),
        compare: symbolsOf(loadCompareStocks()),
    };
}

function applyLists(lists: SavedStocksLists): void {
    replaceFavoriteStocks(stocksFromSymbols(lists.favorites, loadFavoriteStocks()));
    const recents = stocksFromSymbols(lists.recents, loadRecentStocks());
    if (recents.length === 0) clearRecentStocks();
    else replaceRecentStocks(recents);
    saveCompareStocks(stocksFromSymbols(lists.compare, loadCompareStocks()));
}

let applying = false;
let pushTimer: ReturnType<typeof setTimeout> | null = null;
let lastPushed = '';

function pushSoon(): void {
    if (applying) return;
    if (pushTimer) clearTimeout(pushTimer);
    pushTimer = setTimeout(() => {
        const spec = serializeSavedStocksSpec(localLists());
        if (spec === lastPushed) return;
        lastPushed = spec;
        void updateSavedStocksSpec(spec).catch(() => {});
    }, 800);
}

/** Arranca la sincronización; devuelve el unsubscribe. */
export function startSavedStocksSync(): () => void {
    let cancelled = false;
    void (async () => {
        const remote = await getSavedStocksSpec().catch(() => null);
        if (cancelled) return;
        const account = parseSavedStocksSpec(remote);
        if (account) {
            const merged = mergeSavedStocksLists(localLists(), account);
            applying = true;
            try {
                applyLists(merged);
            } finally {
                applying = false;
            }
            const spec = serializeSavedStocksSpec(merged);
            if (spec !== remote) {
                lastPushed = spec;
                void updateSavedStocksSpec(spec).catch(() => {});
            } else {
                lastPushed = spec;
            }
        } else {
            // Sin spec en la cuenta: sube lo local tal cual (primera vez).
            pushSoon();
        }
    })();
    const unsubscribe = subscribeSavedStocks(pushSoon);
    return () => {
        cancelled = true;
        if (pushTimer) clearTimeout(pushTimer);
        unsubscribe();
    };
}
