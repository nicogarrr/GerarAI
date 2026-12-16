// @ts-expect-error TS5097: node --test (--experimental-strip-types) necesita la extensión.
import { searchRelevanceRank } from './relevance.ts';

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
const CORPORATE_SUFFIXES = new Set([
  'INC', 'CORP', 'CORPORATION', 'LTD', 'LIMITED', 'PLC', 'SA', 'SAB', 'NV',
  'AG', 'SE', 'CO', 'COMPANY', 'HOLDING', 'HOLDINGS', 'GROUP', 'THE',
]);

function entityNameKey(name: string | undefined): string {
  if (!name) return '';
  const raw = name
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toUpperCase()
    .split(/[^A-Z0-9]+/)
    .filter(Boolean);
  // Siglas deletreadas pegadas: «Banco Santander, S.A.» y «Banco Santander
  // SA» son el mismo emisor; sin pegarlas, S/A no casaban con el sufijo SA
  // y la misma empresa salía dos veces. Igual «N.V.» frente a NV.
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
  return collapsed.filter((token) => !CORPORATE_SUFFIXES.has(token)).join(' ');
}

function entityKey(symbol: string, name: string | undefined): string {
  const [base, suffix] = symbol.split(/[.-]/);
  // Clase de acciones (BRK.A/BRK.B): cada clase es una fila legítima.
  if (suffix && /^[ABC]$/.test(suffix)) return '';
  const nameKey = entityNameKey(name);
  // Sin nombre real no hay evidencia de misma empresa: si el nombre es el
  // símbolo a secas («MSFT» en MSFT y MSFT.MX) no se funde. Pero un nombre
  // real que se reduce al ticker al quitar sufijos («ASML Holding NV» →
  // ASML) sí es evidencia y debe fundir con ASML.AS.
  const bareName = (name ?? '').trim().toUpperCase();
  if (!base || !nameKey || bareName === base || bareName === symbol) return '';
  return `${base}|${nameKey}`;
}

export function dedupeStocksBySymbol<T extends { symbol: string; name?: string }>(stocks: readonly T[]): T[] {
  const seenSymbols = new Set<string>();
  const seenEntities = new Set<string>();
  const out: T[] = [];
  for (const stock of stocks) {
    const symbol = stock.symbol.trim().toUpperCase().replace(/-/g, '.');
    if (!symbol || seenSymbols.has(symbol)) continue;
    const entity = entityKey(symbol, stock.name);
    if (entity && seenEntities.has(entity)) continue;
    seenSymbols.add(symbol);
    if (entity) seenEntities.add(entity);
    out.push(stock);
  }
  return out;
}
