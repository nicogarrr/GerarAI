/**
 * Relevancia textual ÚNICA del buscador (servidor y paleta comparten escala;
 * antes cada uno tenía su copia y divergían).
 *
 * Orden de intención de quien teclea:
 *   0 símbolo exacto («brk/b» = BRK.B, «san.mc»)
 *   1 nombre exacto de la empresa, sin sufijo societario («apple» → Apple
 *     Inc, «microsoft corporation» → Microsoft Corp, «telefónica» →
 *     Telefonica SA: los acentos no cuentan)
 *   2 el nombre empieza por lo tecleado («ford» → Ford Motor, por delante
 *     de un ticker que solo empieza por FOR) o, con una sola palabra, esa
 *     palabra es exacta dentro del nombre («santander» → Banco Santander
 *     empata con Santander Bank y manda el orden de la fuente, que ya
 *     pone el listado local primero)
 *   3 todas las palabras tecleadas son palabras exactas del nombre, en
 *     cualquier orden («santander banco», «coca cola» = Coca-Cola)
 *   4 prefijo de símbolo («nvd» → NVDA)
 *   5 prefijo de palabra del nombre («micro» → Microsoft, «banco santand»)
 *   6 contiene de pasada
 *   7 sin relación textual (difuso del proveedor / errata): conserva el
 *     orden de la fuente, nunca se inventa una relación.
 */

const CORPORATE_SUFFIXES = new Set([
    'INC', 'CORP', 'CORPORATION', 'LTD', 'LIMITED', 'PLC', 'SA', 'SAB', 'NV',
    'AG', 'SE', 'CO', 'COMPANY', 'HOLDING', 'HOLDINGS', 'GROUP', 'THE',
]);

function fold(text: string): string {
    return text
        .normalize('NFD')
        .replace(/[\u0300-\u036f]/g, '')
        .toUpperCase()
        .trim();
}

/**
 * Palabras significativas: sin acentos ni puntuación, con las siglas
 * deletreadas pegadas («S.A.» → SA, «N.V.» → NV) y sin sufijos
 * societarios. Si quitar sufijos dejara la consulta vacía («group» a
 * secas), se conservan las palabras tal cual: algo se tecleó.
 */
export function searchNameTokens(text: string): string[] {
    const raw = fold(text).split(/[^A-Z0-9]+/).filter(Boolean);
    const collapsed: string[] = [];
    let inSingleLetterRun = false;
    for (const token of raw) {
        if (token.length === 1 && inSingleLetterRun) {
            collapsed[collapsed.length - 1] += token;
        } else {
            collapsed.push(token);
            inSingleLetterRun = token.length === 1;
        }
    }
    const meaningful = collapsed.filter((token) => !CORPORATE_SUFFIXES.has(token));
    return meaningful.length ? meaningful : collapsed;
}

function symbolKey(text: string): string {
    return fold(text).replace(/\s+/g, '').replace(/[/-]/g, '.');
}

export function searchRelevanceRank(
    symbol: string,
    name: string | undefined,
    query: string,
): number {
    const foldedQuery = fold(query);
    if (!foldedQuery) return 0;
    const querySymbol = symbolKey(query);
    const rowSymbol = symbolKey(symbol);
    if (rowSymbol && rowSymbol === querySymbol) return 0;

    const queryTokens = searchNameTokens(query);
    const nameTokens = searchNameTokens(name ?? '');
    if (queryTokens.length && nameTokens.length) {
        if (nameTokens.length === queryTokens.length
            && nameTokens.every((token, i) => token === queryTokens[i])) return 1;
        const startsPhrase = queryTokens.every((token, i) => nameTokens[i] === token);
        if (startsPhrase) return 2;
        if (queryTokens.length === 1 && nameTokens.includes(queryTokens[0])) return 2;
        if (queryTokens.every((token) => nameTokens.includes(token))) return 3;
    }

    if (rowSymbol && querySymbol && !foldedQuery.includes(' ')
        && rowSymbol.startsWith(querySymbol)) return 4;

    if (queryTokens.length && nameTokens.length
        && queryTokens.every((token) => nameTokens.some((word) => word.startsWith(token)))) return 5;

    const foldedName = fold(name ?? '');
    if ((rowSymbol && querySymbol && rowSymbol.includes(querySymbol))
        || (foldedName && foldedName.includes(foldedQuery))
        || (queryTokens.length > 0 && foldedName
            && queryTokens.every((token) => foldedName.includes(token)))) return 6;

    return 7;
}
