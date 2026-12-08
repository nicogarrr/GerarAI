import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getValuationSummaries } from '@/lib/actions/valuation-summary.actions';
import { sectionResponse } from '@/lib/home/section-response';
import { createServerTimer } from '@/lib/home/server-timing';
import type { ValuationSummary } from '@/lib/research/valuation-summary';

/** Resúmenes de valoración de las tarjetas de cartera/watchlist/descubrir:
 *  GET propio para correr EN PARALELO con extended-quotes y analyst-targets
 *  (las server actions de un cliente van en serie, medido en prod
 *  8-dic-2026: POST residual con la lista de símbolos en /portfolio). La
 *  action conserva su auth, el tope de 60 símbolos y el {} honesto. */
async function getHandler(request: Request) {
    const timer = createServerTimer();
    await requireAuthenticatedUser();
    timer.lap('auth');
    const symbols = (new URL(request.url).searchParams.get('symbols') ?? '').split(',');
    return sectionResponse(
        () => getValuationSummaries(symbols),
        {} as Record<string, ValuationSummary>,
        timer,
    );
}

export const GET = withAuthErrors(getHandler);
