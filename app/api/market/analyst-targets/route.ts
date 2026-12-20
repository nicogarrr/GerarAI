import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import {
    getListingAnalystTargetsBatch,
    type AnalystTargetsBatchItem,
    type ListingAnalystTargets,
} from '@/lib/actions/analyst-targets.actions';
import { sectionResponse } from '@/lib/home/section-response';
import { createServerTimer } from '@/lib/home/server-timing';
import type { NextRequest } from 'next/server';

// Mismo tope que la action (ANALYST_TARGETS_BATCH_MAX).
const MAX_ITEMS = 100;

/** Lote de consenso de analistas de las listas (/portfolio y /watchlist):
 *  GET propio para correr EN PARALELO con el resto de lecturas de montaje
 *  (las server actions de un cliente van en serie, medido en prod
 *  7-dic-2026). Formato de items: SYM:QUOTE separados por coma, con QUOTE
 *  vacío = sin listado resuelto (mismo formato de clave que el batching
 *  cliente); QUOTE '-' = sin listado verificado (null explícito: no
 *  consultar ni resolver basics); auth antes de leer parámetros. */
async function getHandler(request: NextRequest) {
    const timer = createServerTimer();
    await requireAuthenticatedUser();
    timer.lap('auth');
    const items: AnalystTargetsBatchItem[] = [];
    const seen = new Set<string>();
    for (const raw of (request.nextUrl.searchParams.get('items') ?? '').split(',')) {
        const key = raw.trim().toUpperCase();
        if (!key || seen.has(key)) continue;
        seen.add(key);
        const sep = key.indexOf(':');
        const symbol = sep === -1 ? key : key.slice(0, sep);
        if (!symbol) continue;
        const quote = sep === -1 ? '' : key.slice(sep + 1);
        items.push({ symbol, quoteSymbol: quote === '' ? undefined : quote === '-' ? null : quote });
        if (items.length >= MAX_ITEMS) break;
    }
    return sectionResponse(
        () => getListingAnalystTargetsBatch(items),
        {} as Record<string, ListingAnalystTargets | null>,
        timer,
    );
}

export const GET = withAuthErrors(getHandler);
