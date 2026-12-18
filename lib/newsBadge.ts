// @ts-expect-error TS5097: extensión explícita para node --experimental-strip-types (guard F149).
import { parseRelatedTickers, tickerBase } from './news-display.ts';

/**
 * F149: insignia de vínculo de un titular de «Noticias destacadas».
 * `article.related` es la lista del proveedor (Finnhub...) de empresas
 * MENCIONADAS: su orden no acredita cuál es la principal del titular.
 * Antes se atribuía el titular a la primera empresa del usuario que
 * apareciera en la lista, aunque fuera solo relacionada: una noticia
 * de MSFT con IBE relacionada se pintaba con logo y nombre de IBE,
 * como si el hecho fuera de Iberdrola. Y tratar la primera de la lista
 * como principal tampoco lo respalda el dato. Ahora:
 * - una sola empresa citada y en cartera -> `holding` (con el símbolo
 *   del usuario): la atribución es inequívoca.
 * - varias citadas -> `mentioned` con la primera citada, rotulada
 *   como mención (nunca como principal ni como tenencia), y la de
 *   cartera que aparezca entre las demás va aparte como relacionada.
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
    const [first, ...rest] = related;
    if (rest.length === 0) {
        const own = ownSymbol(first, owned);
        return own ? { kind: 'holding', ticker: own } : { kind: 'mentioned', ticker: first };
    }
    for (const ticker of rest) {
        const own = ownSymbol(ticker, owned);
        if (own) return { kind: 'mentioned', ticker: first, relatedHolding: own };
    }
    return { kind: 'mentioned', ticker: first };
}
