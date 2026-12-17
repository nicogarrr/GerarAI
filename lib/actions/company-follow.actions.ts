'use server';

import { getWatchlistState } from '@/lib/actions/watchlist.actions';
import { WATCHLIST_FOLLOW_STATE_BUDGET_MS, withinBudget } from '@/lib/watchlist/read-budget';

/** La ficha solo necesita pertenencia, no la lista completa en el cliente.
 * null significa que no pudimos comprobarla, nunca que se pueda añadir. */
export async function getCompanyFollowState(symbol: string): Promise<boolean | null> {
    try {
        const { value } = await withinBudget(getWatchlistState(), WATCHLIST_FOLLOW_STATE_BUDGET_MS);
        if (!value) return null;
        const ticker = symbol.trim().toUpperCase();
        const followed = value.items.some(item => item.symbol.toUpperCase() === ticker);
        if (!value.unavailable) return followed;
        // Lectura caída con última copia buena (stale): un positivo de esa
        // copia sí se puede mostrar («Siguiendo»); si ya se quitó en otra
        // pestaña, el DELETE de dejar de seguir es idempotente (404 = ya
        // no estaba). Un negativo stale no prueba nada —pudo añadirse
        // después— y sigue siendo desconocido, nunca un falso «Seguir».
        return followed ? true : null;
    } catch {
        return null;
    }
}
