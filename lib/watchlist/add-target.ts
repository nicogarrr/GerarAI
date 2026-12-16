import { SYMBOL_VALIDATION } from '@/lib/constants';
import { OPEN_ADD_DIALOG_PARAM, OPEN_ADD_SYMBOL_PARAM } from '@/lib/portfolio/add-dialog-link';
import { looksLikeTicker } from '@/lib/research/ticker-shape';

/** El enlace solo prepara una revisión. No consulta ni modifica la watchlist. */
export function watchlistAddTarget(raw: string | null) {
    const symbol = raw?.trim().toUpperCase();
    if (!symbol || symbol.length > SYMBOL_VALIDATION.MAX_LENGTH
        || !SYMBOL_VALIDATION.PATTERN.test(symbol) || !looksLikeTicker(symbol)) return null;
    return {
        symbol,
        href: `/watchlist?${OPEN_ADD_DIALOG_PARAM}=1&${OPEN_ADD_SYMBOL_PARAM}=${encodeURIComponent(symbol)}`,
    };
}
