// @ts-expect-error TS5097: extensión explícita para node --experimental-strip-types (guard F149).
import { parseRelatedTickers, tickerBase } from './news-display.ts';

/**
 * F149: insignia de vínculo de un titular de «Noticias destacadas».
 * `article.related` es la lista del proveedor (Finnhub...): la PRIMERA
 * empresa es la principal del titular y el resto son relacionadas.
 * Antes se atribuía el titular a la primera empresa del usuario que
 * apareciera en la lista, aunque fuera solo relacionada: una noticia
 * de MSFT con IBE relacionada se pintaba con logo y nombre de IBE,
 * como si el hecho fuera de Iberdrola. Ahora manda la principal:
 * - principal en cartera -> `holding` (con el símbolo del usuario).
 * - principal fuera, relacionada en cartera -> `mentioned` con la
 *   principal y `relatedHolding` aparte, rotulada como relacionada.
 * - ninguna en cartera -> `mentioned` con la principal.
 * Nunca se pinta la lista como un ticker.
 */
export type NewsBadge =
    | { kind: 'holding'; ticker: string }
    | { kind: 'mentioned'; ticker: string; relatedHolding?: string }
    | { kind: 'general' };

function ownSymbol(ticker: string, owned: string[]): string | null {
    return owned.find(
        (symbol) => symbol === ticker || tickerBase(symbol) === tickerBase(ticker),
    ) ?? null;
}

export function newsBadge(
    article: { related?: string | null },
    userSymbols?: string[],
): NewsBadge {
    const related = parseRelatedTickers(article.related);
    if (related.length === 0) return { kind: 'general' };
    const owned = (userSymbols ?? [])
        .map((symbol) => symbol.trim().toUpperCase())
        .filter(Boolean);
    const [principal, ...rest] = related;
    const principalOwn = ownSymbol(principal, owned);
    if (principalOwn) return { kind: 'holding', ticker: principalOwn };
    for (const ticker of rest) {
        const own = ownSymbol(ticker, owned);
        if (own) return { kind: 'mentioned', ticker: principal, relatedHolding: own };
    }
    return { kind: 'mentioned', ticker: principal };
}
