// @ts-expect-error TS5097: extensión explícita para node --experimental-strip-types (guard F149).
import { parseRelatedTickers, tickerBase } from './news-display.ts';

/**
 * F149: insignia de vínculo de un titular de «Noticias destacadas».
 * `article.related` es la compañía QUE MENCIONA el titular según el proveedor
 * (Finnhub...), NO una tenencia del usuario. Solo se afirma vínculo con la
 * cartera cuando el ticker está entre los símbolos reales del usuario.
 * El proveedor manda a veces la lista («AAPL,MSFT»): se atribuye a la
 * primera empresa del usuario que aparezca en ella y, si ninguna es suya,
 * a la primera mencionada; nunca se pinta la lista como un ticker.
 */
export type NewsBadge =
    | { kind: 'holding'; ticker: string }
    | { kind: 'mentioned'; ticker: string }
    | { kind: 'general' };

export function newsBadge(
    article: { related?: string | null },
    userSymbols?: string[],
): NewsBadge {
    const related = parseRelatedTickers(article.related);
    if (related.length === 0) return { kind: 'general' };
    const owned = (userSymbols ?? [])
        .map((symbol) => symbol.trim().toUpperCase())
        .filter(Boolean);
    const holding = related.find((ticker) => owned.some(
        (symbol) => symbol === ticker || tickerBase(symbol) === tickerBase(ticker),
    ));
    if (holding) {
        // Se pinta el símbolo tal como lo tiene el usuario (con su sufijo
        // de bolsa), que es el que enlaza a su ficha.
        const own = owned.find(
            (symbol) => symbol === holding || tickerBase(symbol) === tickerBase(holding),
        );
        return { kind: 'holding', ticker: own ?? holding };
    }
    return { kind: 'mentioned', ticker: related[0] };
}
