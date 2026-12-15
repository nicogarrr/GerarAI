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

/** Arranca la sincronización; devuelve el unsubscribe. */
export function startSavedStocksSync(): () => void {
    let cancelled = false;
    let ready = false;
    let pushTimer: ReturnType<typeof setTimeout> | null = null;
    let lastPushed: string | null = null;
    let writing = false;
    let writeAgain = false;

    async function push(): Promise<void> {
        if (cancelled || !ready) return;
        if (writing) {
            writeAgain = true;
            return;
        }
        const spec = serializeSavedStocksSpec(localLists());
        if (spec === lastPushed) return;
        writing = true;
        try {
            if ((await updateSavedStocksSpec(spec)).ok) lastPushed = spec;
        } catch {
            // Local changes remain available even when the account cannot save.
        } finally {
            writing = false;
            if (writeAgain) {
                writeAgain = false;
                void push();
            }
        }
    }

    function pushSoon(): void {
        if (cancelled || !ready) return;
        if (pushTimer !== null) clearTimeout(pushTimer);
        pushTimer = setTimeout(() => { void push(); }, 800);
    }

    void (async () => {
        const remote = await getSavedStocksSpec().catch(() => null);
        if (cancelled || !remote || remote.status === 'unavailable') return;
        if (remote.status === 'loaded') {
            const account = parseSavedStocksSpec(remote.spec);
            if (!account) return;
            lastPushed = remote.spec;
            applyLists(mergeSavedStocksLists(localLists(), account));
            ready = true;
            void push();
        } else if (remote.status === 'empty') {
            ready = true;
            pushSoon();
        }
    })();
    const unsubscribe = subscribeSavedStocks(pushSoon);
    return () => {
        cancelled = true;
        if (pushTimer !== null) clearTimeout(pushTimer);
        unsubscribe();
    };
}
