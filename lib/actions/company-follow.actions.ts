'use server';

import { getWatchlistState } from '@/lib/actions/watchlist.actions';
import { WATCHLIST_BACKEND_DEADLINE_MS, withinBudget } from '@/lib/watchlist/read-budget';

/** La ficha solo necesita pertenencia, no la lista completa en el cliente.
 * null significa que no pudimos comprobarla, nunca que se pueda añadir. */
export async function getCompanyFollowState(symbol: string): Promise<boolean | null> {
    try {
        const { value } = await withinBudget(getWatchlistState(), WATCHLIST_BACKEND_DEADLINE_MS);
        if (!value || value.unavailable) return null;
        const ticker = symbol.trim().toUpperCase();
        return value.items.some(item => item.symbol.toUpperCase() === ticker);
    } catch {
        return null;
    }
}
