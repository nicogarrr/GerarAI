// @ts-expect-error TS5097: node --test (--experimental-strip-types) necesita la extensión.
import { sameIssuerName, searchRelevanceRank } from './relevance.ts';

/**
 * Orden por relevancia textual (lib/search/relevance), estable dentro de
 * cada nivel: el ticker exacto primero, luego la empresa cuyo nombre es lo
 * tecleado y al final el difuso sin relación, que conserva el orden de la
 * fuente (listado local preferido, distancia de errata…). Antes solo subía
 * el ticker exacto y una empresa exacta podía quedar tras homónimos que
 * solo contenían el término de pasada.
 */
export function rankSearchResults<T extends { symbol: string; name?: string }>(query: string, stocks: readonly T[]): T[] {
  if (!query.trim()) return [...stocks];
  return stocks
    .map((stock, index) => ({ stock, index, rank: searchRelevanceRank(stock.symbol, stock.name, query) }))
    .sort((a, b) => a.rank - b.rank || a.index - b.index)
    .map(({ stock }) => stock);
}

/**
 * Una fila por empresa en la paleta: el proveedor (y las populares) pueden
 * devolver el mismo símbolo dos veces —también con distinta capitalización
 * o separador, BRK.B/BRK-B— y la paleta lo pintaba dos veces, inflaba la
 * cuenta «Empresas (n)» y repetía la key de React. También devuelve la
 * misma empresa en varios listados (MSFT, MSFT.MX, MSFT.DE: mismo ticker
 * base y mismo nombre), que contaban como varias empresas; se funde en la
 * primera aparición, que ya trae relevancia/mercado/prioridad aplicados
 * (si tecleaste el listado exacto, ese va primero y es el que queda).
 * No se funden emisores distintos con el mismo base (ALM Almonty frente a
 * ALM.MC Almirall: el nombre manda) ni clases de acciones (BRK.A/BRK.B,
 * BF.A/BF.B: sufijo de una letra A/B/C es clase, no bolsa). Sin nombre no
 * se funde por entidad: no hay evidencia de que sean la misma empresa.
 * Se descartan filas sin símbolo, que no pueden abrir ninguna ficha.
 */
function symbolBaseAndSuffix(symbol: string): { base: string; suffix: string } {
  const [base, suffix = ''] = symbol.split(/[.-]/);
  return { base, suffix };
}

/**
 * Misma empresa en dos listados: mismo ticker base y nombre del mismo
 * emisor (sameIssuerName: ITX «Industria de Diseño Textil» y ITX.MC
 * «Inditex (Industria de Diseño Textil)» comparten DISENO/TEXTIL aunque el
 * nombre entero difiera). No se funden clases de acciones (BRK.A/BRK.B:
 * sufijo de una letra A/B/C es clase, no bolsa) ni emisores distintos con
 * el mismo base (ALM Almonty frente a ALM.MC Almirall). Sin nombre real
 * no hay evidencia: si el nombre es el símbolo a secas («MSFT» en MSFT y
 * MSFT.MX) no se funde; un nombre real que se reduce al ticker al quitar
 * sufijos («ASML Holding NV») sí es evidencia y funde con ASML.AS.
 */
function sameListedIssuer(
  a: { symbol: string; name?: string },
  b: { symbol: string; name?: string },
): boolean {
  const left = symbolBaseAndSuffix(a.symbol);
  const right = symbolBaseAndSuffix(b.symbol);
  if (!left.base || left.base !== right.base) return false;
  const isClass = (suffix: string) => /^[ABC]$/.test(suffix);
  if (isClass(left.suffix) && isClass(right.suffix)) return false;
  const bareName = (row: { symbol: string; name?: string }, base: string) => {
    const name = (row.name ?? '').trim().toUpperCase();
    return !name || name === base || name === row.symbol;
  };
  if (bareName(a, left.base) || bareName(b, right.base)) return false;
  return sameIssuerName(a.name, b.name);
}

export function dedupeStocksBySymbol<T extends { symbol: string; name?: string }>(stocks: readonly T[]): T[] {
  const seenSymbols = new Set<string>();
  const out: T[] = [];
  for (const stock of stocks) {
    const symbol = stock.symbol.trim().toUpperCase().replace(/-/g, '.');
    if (!symbol || seenSymbols.has(symbol)) continue;
    // Se conserva la primera aparición: en la paleta manda favorito >
    // reciente > popular, y en resultados el orden ya trae relevancia y
    // mercado canónico aplicados por el servidor.
    if (out.some((kept) => sameListedIssuer(
      { symbol, name: stock.name },
      { symbol: kept.symbol.trim().toUpperCase().replace(/-/g, '.'), name: kept.name },
    ))) continue;
    seenSymbols.add(symbol);
    out.push(stock);
  }
  return out;
}
