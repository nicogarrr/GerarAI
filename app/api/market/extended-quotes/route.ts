import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getExtendedQuotes } from '@/lib/actions/watchlist.actions';
import { sectionResponse } from '@/lib/home/section-response';
import { createServerTimer } from '@/lib/home/server-timing';
import type { ExtendedQuote } from '@/lib/market/extended-quote';
import type { NextRequest } from 'next/server';

// Mismo tope que la action (EXTENDED_QUOTES_BATCH_MAX).
const MAX_SYMBOLS = 100;

/** Lote pre/post-mercado de las listas (/portfolio y /watchlist): GET propio
 *  para correr EN PARALELO con el resto de lecturas de montaje (las server
 *  actions de un cliente van en serie, medido en prod 7-dic-2026). Auth antes
 *  de leer parámetros; la action conserva su dedupe y su null por símbolo. */
async function getHandler(request: NextRequest) {
    const timer = createServerTimer();
    await requireAuthenticatedUser();
    timer.lap('auth');
    const symbols = Array.from(new Set(
        (request.nextUrl.searchParams.get('symbols') ?? '')
            .split(',')
            .map((s) => s.trim().toUpperCase())
            .filter(Boolean),
    )).slice(0, MAX_SYMBOLS);
    return sectionResponse(() => getExtendedQuotes(symbols), {} as Record<string, ExtendedQuote | null>, timer);
}

export const GET = withAuthErrors(getHandler);
