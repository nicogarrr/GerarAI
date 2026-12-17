// Static identity data, NOT prices. Mirrored from REVIEWED_ISSUERS in
// data-engine/app/services/cnmv_mapping.py (CNMV-reviewed .MC aliases only).
// @ts-expect-error TS5097: explicit path also supports node strip-types tests.
import { foldSearchQuery, searchWordsMatch, searchWordVariants } from '../search-query.ts';
// @ts-expect-error TS5097: explicit path also supports node strip-types tests.
import { rankSearchResults } from '../search/rank-search-results.ts';
// @ts-expect-error TS5097: explicit path also supports node strip-types tests.
import { sameIssuerName } from '../search/relevance.ts';
// @ts-expect-error TS5097: explicit path also supports node strip-types tests.
import { osaDistance } from '../search/osa-distance.ts';
import listings from './spanish-listings.json' with { type: 'json' };

// Palabras que no identifican a un emisor solas (espejo de
// _GENERIC_FIRST_WORDS en data-engine): una errata sobre «banco» no debe
// sugerir todos los bancos.
const GENERIC_WORDS = new Set([
    'grupo', 'group', 'banco', 'bank', 'compania', 'company', 'energia',
    'energy', 'capital', 'servicios', 'services', 'internacional',
    'international', 'general', 'nacional', 'national',
]);

function wordsOf(text: string): string[] {
    return foldSearchQuery(text).toLowerCase().match(/[a-z0-9]+/g) ?? [];
}

type ListingRow = (typeof listings)[number];

function fuzzySpanishMatches(query: string): ListingRow[] {
    // Misma política de errata que master/SEC: palabra ≥ 5 letras,
    // distancia 1 hasta 7 y 2 desde 8, contra CADA palabra del nombre o
    // alias («santader» -> BANCO SANTANDER, «inditx» -> Inditex). Solo se
    // llama sin coincidencias literales: nunca desplaza una exacta.
    // Las genericas no identifican ni en la consulta («banco santader» casa
    // por santader); el resto debe casar TODAS: «nonexistent-corporation-xyz»
    // devolvia las CORPORACION por una sola palabra parecida.
    const isGeneric = (w: string) => searchWordVariants(w).some((v) => GENERIC_WORDS.has(v));
    const queryKeys = wordsOf(query).filter(
        (w) => w.length >= 5 && /^[a-z]+$/.test(w) && !isGeneric(w),
    );
    if (!queryKeys.length) return [];
    const scored: { row: ListingRow; distance: number; index: number }[] = [];
    listings.forEach((row, index) => {
        const keys = new Set(
            [row.name, ...row.aliases].flatMap(wordsOf)
                .filter((w) => w.length >= 5 && /^[a-z]+$/.test(w) && !GENERIC_WORDS.has(w)),
        );
        let worst = 0;
        for (const qKey of queryKeys) {
            const limit = qKey.length <= 7 ? 1 : 2;
            let best = Number.POSITIVE_INFINITY;
            for (const key of keys) {
                const distance = osaDistance(qKey, key, limit);
                // osaDistance corta en limit+1: ese centinela no es una
                // coincidencia, solo «demasiado lejos».
                if (distance <= limit) best = Math.min(best, distance);
            }
            if (best > limit) { worst = Number.POSITIVE_INFINITY; break; }
            worst = Math.max(worst, best);
        }
        if (worst <= 2) scored.push({ row, distance: worst, index });
    });
    return scored
        .sort((a, b) => a.distance - b.distance || a.index - b.index)
        .slice(0, 5)
        .map(({ row }) => row);
}

export function searchSpanishListings(query: string): StockWithWatchlistStatus[] {
    const folded = foldSearchQuery(query).toUpperCase();
    if (folded.length < 2) return [];
    const tokens = folded.split(' ').filter(Boolean);
    const matches = listings.filter((row) => {
        const values = [row.symbol, row.name, ...row.aliases]
            .map((value) => foldSearchQuery(value).toUpperCase());
        if (values.some((value) => value.includes(folded))) return true;
        // Palabras en cualquier orden («santander banco», «caixa bank») y en
        // singular/plural («bancos santander», «telefonicas»): cada palabra
        // tecleada debe aparecer en el conjunto nombre/alias, como palabra
        // entera en su otra forma o como fragmento de lo tecleado a medias.
        const haystack = values.join(' ');
        const haystackTokens = haystack.match(/[A-Z0-9]+/g) ?? [];
        return tokens.every((token) => haystack.includes(token)
            || haystackTokens.some((word) => searchWordsMatch(token, word)));
    });
    const rows = matches.length ? matches : fuzzySpanishMatches(query);
    return rankSearchResults(query, rows).slice(0, 15).map((row) => ({
            symbol: row.symbol, name: row.name, exchange: 'BME',
            type: 'Common Stock', isInWatchlist: false,
        }));
}

/**
 * Identidad conocida de cada listado español: nombre y alias revisados
 * (Inditex = Industria de Diseño Textil). Es la evidencia que permite
 * fundir el listado desnudo del master/proveedor (ITX, TEF) con el .MC
 * aunque los nombres que trae cada fuente no compartan término, y saber
 * cuál es el mercado correcto: el .MC de BME, no el ADR desnudo.
 */
const SPANISH_LISTING_BY_SYMBOL = new Map(listings.map((row) => [row.symbol, row]));
const SPANISH_LISTING_BY_BASE = new Map(
    listings.map((row) => [row.symbol.split('.')[0], row]),
);

function baseOf(symbol: string): string {
    return symbol.toUpperCase().split('.')[0];
}

function isSpanishCanonical(symbol: string): boolean {
    return SPANISH_LISTING_BY_SYMBOL.has(symbol.toUpperCase());
}

/**
 * ¿Es esta fila el mismo emisor que el listado español conocido de su
 * ticker base? El nombre debe casar con la identidad revisada (nombre o
 * alias): ITX «Industria de Diseño Textil SA» e ITX «Inditex» sí; ALM
 * «Almonty Industries» frente a ALM.MC Almirall no, y se conserva.
 */
function matchesSpanishListing(row: StockWithWatchlistStatus): boolean {
    const listing = SPANISH_LISTING_BY_BASE.get(baseOf(row.symbol));
    if (!listing) return false;
    if (isSpanishCanonical(row.symbol)) return true;
    // Sin el alias con sufijo («ITX.MC»): su primer token es el propio
    // ticker base y fundiría cualquier fila con el nombre a secas.
    return [listing.name, ...listing.aliases.filter((alias) => !alias.includes('.'))].some(
        (identity) => sameIssuerName(row.name, identity),
    );
}

function sameMergedIssuer(
    a: StockWithWatchlistStatus,
    b: StockWithWatchlistStatus,
): boolean {
    if (baseOf(a.symbol) !== baseOf(b.symbol)) return false;
    const suffixOf = (symbol: string) => symbol.toUpperCase().split('.')[1] ?? '';
    const isClass = (suffix: string) => /^[ABC]$/.test(suffix);
    if (isClass(suffixOf(a.symbol)) && isClass(suffixOf(b.symbol))) return false;
    if (sameIssuerName(a.name, b.name)) return true;
    // Nombre comercial en una fuente y razón social en otra, sin término
    // compartido: la identidad revisada del listado .MC decide.
    return (isSpanishCanonical(a.symbol) && matchesSpanishListing(b))
        || (isSpanishCanonical(b.symbol) && matchesSpanishListing(a));
}

export function mergeSpanishListings(
    query: string,
    local: StockWithWatchlistStatus[],
    remote: StockWithWatchlistStatus[],
): StockWithWatchlistStatus[] {
    const q = foldSearchQuery(query).toUpperCase();
    const qTokens = q.split(' ').filter(Boolean);
    const preferred = new Set(listings.filter((row) =>
        [row.name, ...row.aliases.filter((alias) => !alias.includes('.'))]
            .some((name) => {
                const value = foldSearchQuery(name).toUpperCase();
                if (value === q || value.startsWith(q)) return true;
                // Plural tecleado («telefonicas», «bancos santander»): el
                // listado local sigue siendo el preferido aunque la forma
                // indexada sea singular.
                const valueTokens = value.match(/[A-Z0-9]+/g) ?? [];
                return qTokens.length > 0 && qTokens.every(
                    (token, i) => valueTokens[i] !== undefined
                        && searchWordsMatch(token, valueTokens[i]),
                );
            }),
    ).map((row) => row.symbol));
    const ordered = [
        ...local.filter((row) => preferred.has(row.symbol)),
        ...remote,
        ...local.filter((row) => !preferred.has(row.symbol)),
    ];
    // Relevancia antes de recortar a 15 (auditorías 9/10/11): el ticker
    // exacto va primero aunque el proveedor lo devuelva 5.º; estable en el
    // resto, así el preferido BME y el orden remoto se conservan.
    const ranked = rankSearchResults(query, ordered);
    const deduped = ranked.filter((row, index) => ranked.findIndex((other) =>
        other.symbol.toUpperCase() === row.symbol.toUpperCase()) === index);
    // Mismo emisor dos veces: el master devuelve el canonico desnudo (SAN,
    // ITX, TEF) y otra fuente el listado con sufijo (SAN.MC, MSFT.MX);
    // ambas abren la misma ficha y ocupaban dos filas. Se funde en una,
    // conservando la posición de la primera, pero con el mercado correcto:
    // si una de las filas es el listado español conocido (.MC en BME), esa
    // es la que queda aunque el desnudo exacto tecleado («TEF») la hubiera
    // puesto segunda o el nombre comercial («Inditex») no compartiera
    // término con la razón social («Industria de Diseño Textil»). Fuera de
    // los listados españoles manda la primera aparición (MSFT sobre
    // MSFT.MX). Emisores distintos con el mismo base no se funden (ALM
    // Almonty frente a ALM.MC Almirall: el nombre manda).
    const out: StockWithWatchlistStatus[] = [];
    for (const row of deduped) {
        const existingIndex = out.findIndex((other) => sameMergedIssuer(other, row));
        if (existingIndex < 0) {
            out.push(row);
        } else if (isSpanishCanonical(row.symbol)
            && !isSpanishCanonical(out[existingIndex].symbol)) {
            out[existingIndex] = row;
        }
    }
    return out.slice(0, 15);
}
