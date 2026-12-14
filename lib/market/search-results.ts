import { foldSearchQuery } from '../search-query';
import { parseTickerCommand } from '../research/ticker-commands';

/**
 * Un resultado por emisor en el buscador. Finnhub devuelve el ADR/listado
 * principal ("ASML", USD) y el listado base ("ASML.AS", EUR) del mismo emisor
 * como valores distintos, y ambos abren la misma ficha. Se conserva el
 * listado con sufijo de mercado y se oculta el simbolo desnudo SOLO si el
 * primer termino del nombre coincide (ALM Almonty vs ALM.MC Almirall no se
 * funden).
 */
export type SearchRow = { symbol: string; description?: string; displaySymbol?: string; type?: string };

function firstNameToken(description: string | undefined): string {
    return (description ?? '')
        .toUpperCase()
        .replace(/[^A-Z0-9 ]/g, ' ')
        .trim()
        .split(/\s+/)[0] ?? '';
}

export function onePerIssuer<T extends SearchRow>(rows: T[], query = ''): T[] {
    const suffixed = rows.filter((r) => r.symbol.includes('.'));
    const q = query.trim().toUpperCase();
    // Ticker exacto escrito por el usuario (KO, ASTS): gana el listado desnudo
    // y se ocultan los listados con sufijo del mismo emisor (KO.MX, KO.VI).
    const exactBare = q && !q.includes('.') ? rows.find((r) => r.symbol.toUpperCase() === q) : undefined;
    const exactToken = exactBare ? firstNameToken(exactBare.description) : '';
    return rows.filter((row) => {
        if (exactBare) {
            if (row === exactBare) return true;
            if (
                row.symbol.includes('.') &&
                row.symbol.toUpperCase().startsWith(`${q}.`) &&
                exactToken &&
                firstNameToken(row.description) === exactToken
            ) {
                return false;
            }
        }
        if (row.symbol.includes('.')) return true;
        const token = firstNameToken(row.description);
        if (!token) return true;
        return !suffixed.some(
            (other) =>
                other.symbol.toUpperCase().startsWith(`${row.symbol.toUpperCase()}.`) &&
                firstNameToken(other.description) === token,
        );
    });
}

/** Coincidencia exacta de simbolo primero (SAP SE antes que Saputo SAP.TO); el resto conserva el orden. */
export function exactSymbolFirst<T extends SearchRow>(rows: T[], query: string): T[] {
    const q = query.trim().toUpperCase();
    if (!q) return rows;
    const exact = (r: T) => r.symbol.toUpperCase() === q || (r.displaySymbol ?? '').toUpperCase() === q;
    return [...rows.filter(exact), ...rows.filter((r) => !exact(r))];
}

// Mercados con suficiente liquidez para ir antes que el resto de sufijos.
const LIQUID_SUFFIXES = new Set(['MC', 'L', 'PA', 'AS', 'DE', 'MI', 'SW', 'TO', 'HK', 'T', 'AX', 'WA', 'IR']);

function marketRank(r: SearchRow): number {
    const sym = r.symbol.toUpperCase();
    const idx = sym.lastIndexOf('.');
    if (idx < 0) return 0; // listado desnudo (EE. UU.)
    return LIQUID_SUFFIXES.has(sym.slice(idx + 1)) ? 1 : 2;
}

/**
 * Orden por mercado: EE. UU. primero, luego bolsas líquidas, luego el resto.
 * Una coincidencia exacta con lo escrito (query) conserva el primer puesto y
 * el orden de Finnhub se mantiene dentro de cada grupo (CPT: Camden antes que CPT.BK).
 */
function relevanceRank(r: SearchRow, q: string): number {
    if (!q) return 0;
    const symbol = foldSearchQuery(r.symbol).toUpperCase();
    const name = foldSearchQuery(r.description ?? '').toUpperCase();
    if (symbol.startsWith(q)) return 0;
    if (name === q || name.startsWith(`${q} `) || name.startsWith(`${q}-`)) return 1;
    if (name.split(/[^A-Z0-9]+/).some((word) => word.startsWith(q))) return 2;
    if (symbol.includes(q) || name.includes(q)) return 3;
    return 4;
}

export function marketPriority<T extends SearchRow>(rows: T[], query: string): T[] {
    const q = foldSearchQuery(query).trim().toUpperCase();
    const exact = (r: T) => !!q && (r.symbol.toUpperCase() === q || (r.displaySymbol ?? '').toUpperCase() === q);
    const rest = rows.filter((r) => !exact(r));
    // Relevancia textual ANTES que mercado: buscar un nombre («microsoft»,
    // «tesis») no debe poner delante listados líquidos que solo contienen
    // el término de pasada; el mercado desempata dentro de cada nivel.
    const ranked = rest
        .map((r, i) => ({ r, i, rel: relevanceRank(r, q), k: marketRank(r) }))
        .sort((a, b) => a.rel - b.rel || a.k - b.k || a.i - b.i)
        .map((x) => x.r);
    return [...rows.filter(exact), ...ranked];
}

/**
 * Consulta con forma de ticker corto (2-5 caracteres, p. ej. AAPL, NVDA,
 * DCA, BRK.B): la intención es un símbolo, no un nombre. En texto libre
 * («google», «banco santander») el difuso del proveedor es la función, no
 * el bug: ahí no se filtra nada.
 */
export function isShortTickerQuery(query: string): boolean {
    return /^[A-Z][A-Z0-9.-]{1,4}$/.test(foldSearchQuery(query).toUpperCase());
}

/**
 * Relevancia en consultas de ticker corto (A11, verificación en vivo
 * 2026-12-11): el difuso de Finnhub devolvía empresas que no contienen lo
 * tecleado — «AAPL» devolvía BBGI/BBG/BAM/BAH sin Apple Inc, y «DCA» ponía
 * NVDA primera sin contener «DCA». En esas consultas solo sobrevive la fila
 * cuyo símbolo o nombre contiene lo tecleado (con comando de ficha, «ASTS
 * FA», manda la parte del ticker). El resto conserva el orden del proveedor
 * y las consultas de texto libre no se tocan.
 */
export function relevantSearchResults<T extends SearchRow>(rows: T[], query: string): T[] {
    const command = parseTickerCommand(query.trim());
    const effective = command ? command.ticker : query.trim();
    if (!isShortTickerQuery(effective)) return rows;
    const needle = foldSearchQuery(effective).toUpperCase();
    return rows.filter((row) => {
        const symbol = foldSearchQuery(row.symbol || '').toUpperCase();
        const display = foldSearchQuery(row.displaySymbol || '').toUpperCase();
        const name = foldSearchQuery(row.description || '').toUpperCase();
        return symbol.includes(needle) || display.includes(needle) || name.includes(needle);
    });
}
