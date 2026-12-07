import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getPopularStocks } from '@/lib/actions/finnhub.actions';
import { sectionResponse } from '@/lib/home/section-response';
import { createServerTimer } from '@/lib/home/server-timing';
import type { PopularStocksResult } from '@/lib/popular-stocks-loader';

const FALLBACK: PopularStocksResult = { status: 'error' };

/** Populares del buscador (Ctrl+K): GET propio para que el calentado y la
 *  apertura corran EN PARALELO con las secciones del inicio en vez de
 *  encolarse tras ellas (las server actions de un cliente van en serie,
 *  medido en prod 7-dic-2026). La action decide ok/error con su misma
 *  lógica; un lanzo inesperado degrada a {status:'error'} (la caché
 *  compartida del cliente nunca guarda fallos). */
async function getHandler() {
    const timer = createServerTimer();
    await requireAuthenticatedUser();
    timer.lap('auth');
    return sectionResponse(() => getPopularStocks(), FALLBACK, timer);
}

export const GET = withAuthErrors(getHandler);
