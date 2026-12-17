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
 *   Los acentos no cuentan (plegado NFD) y el plural español tampoco:
 *   «telefonicas», «bancos» o «acciones» casan con Telefonica, Banco y
 *   Accion como palabra exacta, no como difuso (lib/search-query).
 */

// @ts-expect-error TS5097: node --test (--experimental-strip-types) necesita la extensión.
import { searchWordsMatch } from '../search-query.ts';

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

const tokenMatches = (a: string, b: string): boolean => searchWordsMatch(a, b);
const tokenIn = (token: string, tokens: readonly string[]): boolean =>
    tokens.some((word) => tokenMatches(token, word));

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
            && nameTokens.every((token, i) => tokenMatches(token, queryTokens[i]))) return 1;
        const startsPhrase = queryTokens.every((token, i) => nameTokens[i] !== undefined && tokenMatches(nameTokens[i], token));
        if (startsPhrase) return 2;
        if (queryTokens.length === 1 && tokenIn(queryTokens[0], nameTokens)) return 2;
        if (queryTokens.every((token) => tokenIn(token, nameTokens))) return 3;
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

/**
 * ¿Dos nombres son el mismo emisor? Antes se exigía el mismo nombre entero
 * (paleta) o el mismo primer término (proveedor/fusión española), y la
 * misma empresa con nombre comercial en un listado y razón social en otro
 * salía dos veces: ITX «Industria de Diseño Textil SA» frente a ITX.MC
 * «Inditex (Industria de Diseño Textil)». Ahora basta un término
 * significativo compartido (DISENO/TEXTIL), sin contar genéricos que no
 * identifican a nadie: «Banco Santander» y «Banco Sabadell» solo comparten
 * BANCO y NO son el mismo emisor, igual que ALM Almonty y ALM.MC Almirall
 * no comparten nada. El primer término también identifica si es corto
 * («ACS» en «ACS Actividades…»). Los llamadores solo comparan listados
 * con el mismo ticker base, así que un término compartido es evidencia
 * fuerte; sin nombre no hay evidencia y no se funde.
 */
const GENERIC_NAME_TOKENS = new Set([
    'BANCO', 'BANK', 'GRUPO', 'COMPANIA', 'ENERGIA', 'ENERGY', 'CAPITAL',
    'SERVICIOS', 'SERVICES', 'INTERNACIONAL', 'INTERNATIONAL', 'GENERAL',
    'NACIONAL', 'NATIONAL', 'INDUSTRIA', 'INDUSTRIES', 'INDUSTRY',
    'DE', 'DEL', 'LA', 'EL', 'LOS', 'LAS', 'Y', 'E', 'EN', 'A', 'OF', 'AND',
]);

function significantNameTokens(name: string | undefined): string[] {
    return searchNameTokens(name ?? '').filter(
        (token) => token.length >= 3 && !GENERIC_NAME_TOKENS.has(token),
    );
}

export function sameIssuerName(a: string | undefined, b: string | undefined): boolean {
    const tokensA = significantNameTokens(a);
    const tokensB = significantNameTokens(b);
    if (!tokensA.length || !tokensB.length) return false;
    if (tokensA[0] === tokensB[0]) return true;
    const setB = new Set(tokensB);
    return tokensA.some((token) => token.length >= 4 && setB.has(token));
}
