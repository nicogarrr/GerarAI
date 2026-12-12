import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getSearchPrioritySymbols, type SearchPrioritySymbols } from '@/lib/actions/search-priority.actions';
import { sectionResponse } from '@/lib/home/section-response';
import { createServerTimer } from '@/lib/home/server-timing';

const FALLBACK: SearchPrioritySymbols = { portfolio: [], watchlist: [] };

/** Simbolos propios del buscador: GET propio (como /api/search/popular)
 *  para no encolarse tras las server actions del cliente. Un fallo
 *  degrada a listas vacias: sin impulso, nunca un buscador roto. */
async function getHandler() {
    const timer = createServerTimer();
    await requireAuthenticatedUser();
    timer.lap('auth');
    return sectionResponse(() => getSearchPrioritySymbols(), FALLBACK, timer);
}

export const GET = withAuthErrors(getHandler);
