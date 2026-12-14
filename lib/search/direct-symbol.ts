import { normalizeNavSearchTerm } from './nav-search';

/**
 * ¿Ofrecer «abrir la ficha de X» para lo tecleado?
 *
 * Auditoría 0d1ed8cf: buscar «Microsoft» contaba 2 empresas porque, junto a
 * MSFT, la paleta añadía el pseudo-símbolo directo MICROSOFT (cabía en la
 * validación genérica de símbolos, hasta 10 caracteres). Lo directo solo
 * tiene sentido con forma de ticker de verdad (base de hasta 6 caracteres y
 * sufijo de bolsa opcional, p. ej. KO, ASTS, SAN.MC, BRK.B) y nunca cuando
 * lo tecleado ya es el nombre de una empresa devuelta («apple» → Apple Inc,
 * «microsoft» → Microsoft Corp) ni cuando es una sección exacta de la app
 * («tesis» → Biblioteca): ahí lo tecleado no es un símbolo.
 */
const TICKER_SHAPE = /^[A-Z][A-Z0-9]{0,5}([.-][A-Z]{1,3})?$/;

export function directSymbolFor(
    query: string,
    stocks: readonly { symbol: string; name: string }[],
    hasExactNavMatch: boolean,
): string | null {
    const typed = query.trim().toUpperCase();
    if (!typed || hasExactNavMatch || !TICKER_SHAPE.test(typed)) return null;
    if (stocks.some((stock) => stock.symbol.trim().toUpperCase() === typed)) return null;
    const needle = normalizeNavSearchTerm(query);
    const nameMatch = stocks.some((stock) => {
        const name = normalizeNavSearchTerm(stock.name);
        return name === needle || name.startsWith(`${needle} `) || name.startsWith(`${needle}-`);
    });
    return nameMatch ? null : typed;
}
