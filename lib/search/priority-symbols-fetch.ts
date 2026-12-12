import { TIMEOUTS } from '@/lib/constants';

/**
 * Simbolos propios (cartera/seguimiento) via route handler GET, mismo
 * patron que las populares: modulo minimo sin dependencias de servidor
 * para la paleta, y nunca lanza (un fallo es «sin impulso», el buscador
 * funciona igual y la proxima apertura reintenta).
 */
export type SearchPrioritySymbols = {
    portfolio: string[];
    watchlist: string[];
};

const EMPTY: SearchPrioritySymbols = { portfolio: [], watchlist: [] };

function cleanList(value: unknown): string[] {
    if (!Array.isArray(value)) return [];
    return value.filter((item): item is string => typeof item === 'string' && item.length > 0);
}

export async function fetchPrioritySymbols(): Promise<SearchPrioritySymbols> {
    try {
        const res = await fetch('/api/search/priority', {
            cache: 'no-store',
            signal: AbortSignal.timeout(TIMEOUTS.API_REQUEST),
        });
        if (!res.ok) return EMPTY;
        const body = (await res.json()) as {
            data: SearchPrioritySymbols | null;
            error: string | null;
        };
        if (body.error || !body.data) return EMPTY;
        return {
            portfolio: cleanList(body.data.portfolio),
            watchlist: cleanList(body.data.watchlist),
        };
    } catch {
        return EMPTY;
    }
}
