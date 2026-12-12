'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';
import type { SearchPrioritySymbols } from '@/lib/search/priority-symbols-fetch';

export type { SearchPrioritySymbols };

/**
 * Símbolos propios (cartera y seguimiento) para que el buscador ponga lo
 * tuyo primero. Una sola llamada al abrir la paleta, no por tecla; solo
 * tickers, sin precios ni importes. Cada fuente degrada por separado: si
 * una falla, la otra sigue impulsando y el buscador funciona igual.
 */
type WatchlistRow = { symbol?: unknown };
type PositionsPage = { items?: { ticker?: unknown }[] };

function cleanSymbols(values: unknown[]): string[] {
    const seen = new Set<string>();
    for (const value of values) {
        if (typeof value !== 'string') continue;
        const symbol = value.trim().toUpperCase();
        if (symbol) seen.add(symbol);
    }
    return [...seen];
}

export async function getSearchPrioritySymbols(): Promise<SearchPrioritySymbols> {
    await requireAuthenticatedUser();
    const [watchlist, positions] = await Promise.allSettled([
        researchRequest<WatchlistRow[]>('/api/watchlist'),
        researchRequest<PositionsPage>('/api/portfolio/positions?page=1&page_size=200', { fast: true }),
    ]);
    return {
        watchlist: watchlist.status === 'fulfilled' && Array.isArray(watchlist.value)
            ? cleanSymbols(watchlist.value.map((row) => row?.symbol))
            : [],
        portfolio: positions.status === 'fulfilled' && Array.isArray(positions.value?.items)
            ? cleanSymbols(positions.value.items.map((row) => row?.ticker))
            : [],
    };
}
