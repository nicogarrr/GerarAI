import { foldSearchQuery } from '../search-query';
import { parseTickerCommand } from '../research/ticker-commands';
import { sameIssuerName, searchRelevanceRank } from '../search/relevance';

/**
 * Un resultado por emisor en el buscador. Finnhub devuelve el ADR/listado
 * principal ("ASML", USD) y el listado base ("ASML.AS", EUR) del mismo emisor
 * como valores distintos, y ambos abren la misma ficha. También devuelve el
 * mismo emisor en dos bolsas con sufijo (TEF.MC y TEF.DE). Se conserva UN
 * listado: el ticker exacto tecleado si lo hay (KO gana a KO.VI); si no, el
 * listado con sufijo frente al desnudo, y entre sufijos el mercado más
 * líquido (TEF.MC antes que TEF.DE). Solo se funden listados con el mismo
 * ticker base cuyo nombre sea el mismo emisor (sameIssuerName, con acentos
 * plegados y término significativo compartido: ITX «Industria de Diseño
 * Textil» y ITX.MC «Inditex» a secas no comparten término y los funde la
 * fusión española, que conoce el alias; ALM Almonty vs ALM.MC Almirall no
 * se funden nunca). Sin descripción no hay evidencia y no se oculta nada.
 * Las clases de acciones (BRK.A/BRK.B) son filas legítimas distintas.
 */
export type SearchRow = { symbol: string; description?: string; displaySymbol?: string; type?: string };

// Mercados con suficiente liquidez para ir antes que el resto de sufijos;
// el orden de la lista desempata entre sufijos del mismo emisor.
const LIQUID_SUFFIXES = ['MC', 'L', 'PA', 'AS', 'DE', 'MI', 'SW', 'TO', 'HK', 'T', 'AX', 'WA', 'IR'];

function baseAndSuffix(symbol: string): { base: string; suffix: string } {
    const upper = symbol.toUpperCase();
    const idx = upper.indexOf('.');
    return idx < 0
        ? { base: upper, suffix: '' }
        : { base: upper.slice(0, idx), suffix: upper.slice(idx + 1) };
}

function suffixRank(suffix: string): number {
    if (!suffix) return LIQUID_SUFFIXES.length + 1; // desnudo: tras cualquier sufijo
    const idx = LIQUID_SUFFIXES.indexOf(suffix);
    return idx >= 0 ? idx : LIQUID_SUFFIXES.length;
}

function sameIssuerRows(a: SearchRow, b: SearchRow): boolean {
    const left = baseAndSuffix(a.symbol);
    const right = baseAndSuffix(b.symbol);
    if (!left.base || left.base !== right.base) return false;
    const isClass = (suffix: string) => /^[ABC]$/.test(suffix);
    if (isClass(left.suffix) && isClass(right.suffix)) return false;
    return sameIssuerName(a.description, b.description);
}

export function onePerIssuer<T extends SearchRow>(rows: T[], query = ''): T[] {
    const q = query.trim().toUpperCase();
    const kept: T[] = [];
    for (const row of rows) {
        const existingIndex = kept.findIndex((other) => sameIssuerRows(other, row));
        if (existingIndex < 0) {
            kept.push(row);
            continue;
        }
        const existing = kept[existingIndex];
        // Ticker exacto escrito por el usuario (KO, ASTS): ese listado gana
        // y los demás del mismo emisor se ocultan. Sin exacto manda el
        // sufijo de mercado más líquido; a igualdad, la primera aparición.
        const rowExact = q !== '' && row.symbol.toUpperCase() === q;
        const existingExact = q !== '' && existing.symbol.toUpperCase() === q;
        if (rowExact && !existingExact) {
            kept[existingIndex] = row;
        } else if (!existingExact && !rowExact
            && suffixRank(baseAndSuffix(row.symbol).suffix)
                < suffixRank(baseAndSuffix(existing.symbol).suffix)) {
            kept[existingIndex] = row;
        }
    }
    return kept;
}

/** Coincidencia exacta de simbolo primero (SAP SE antes que Saputo SAP.TO); el resto conserva el orden. */
export function exactSymbolFirst<T extends SearchRow>(rows: T[], query: string): T[] {
    const q = query.trim().toUpperCase();
    if (!q) return rows;
    const exact = (r: T) => r.symbol.toUpperCase() === q || (r.displaySymbol ?? '').toUpperCase() === q;
    return [...rows.filter(exact), ...rows.filter((r) => !exact(r))];
}

function marketRank(r: SearchRow): number {
    const sym = r.symbol.toUpperCase();
    const idx = sym.lastIndexOf('.');
    if (idx < 0) return 0; // listado desnudo (EE. UU.)
    return LIQUID_SUFFIXES.includes(sym.slice(idx + 1)) ? 1 : 2;
}

/**
 * Orden por mercado: EE. UU. primero, luego bolsas líquidas, luego el resto.
 * Una coincidencia exacta con lo escrito (query) conserva el primer puesto y
 * el orden de Finnhub se mantiene dentro de cada grupo (CPT: Camden antes que CPT.BK).
 */
export function marketPriority<T extends SearchRow>(rows: T[], query: string): T[] {
    const q = foldSearchQuery(query).trim().toUpperCase();
    const exact = (r: T) => !!q && (r.symbol.toUpperCase() === q || (r.displaySymbol ?? '').toUpperCase() === q);
    const rest = rows.filter((r) => !exact(r));
    // Relevancia textual ANTES que mercado: buscar un nombre («microsoft»,
    // «tesis») no debe poner delante listados líquidos que solo contienen
    // el término de pasada; el mercado desempata dentro de cada nivel.
    const ranked = rest
        .map((r, i) => ({ r, i, rel: searchRelevanceRank(r.symbol, r.description, query), k: marketRank(r) }))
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
