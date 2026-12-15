/** Move an exact ticker to the front without changing the existing source order otherwise. */
export function rankSearchResults<T extends { symbol: string }>(query: string, stocks: readonly T[]): T[] {
  const ticker = query.trim().toUpperCase();
  if (!ticker) return [...stocks];
  const exact: T[] = [];
  const rest: T[] = [];
  for (const stock of stocks) {
    (stock.symbol.trim().toUpperCase() === ticker ? exact : rest).push(stock);
  }
  return [...exact, ...rest];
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
  'AG', 'SE', 'CO', 'COMPANY', 'HOLDINGS', 'GROUP', 'THE',
]);

function entityNameKey(name: string | undefined): string {
  if (!name) return '';
  const tokens = name
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toUpperCase()
    .replace(/[^A-Z0-9]+/g, ' ')
    .trim()
    .split(/\s+/)
    .filter((token) => token && !CORPORATE_SUFFIXES.has(token));
  return tokens.join(' ');
}

function entityKey(symbol: string, name: string | undefined): string {
  const [base, suffix] = symbol.split(/[.-]/);
  // Clase de acciones (BRK.A/BRK.B): cada clase es una fila legítima.
  if (suffix && /^[ABC]$/.test(suffix)) return '';
  const nameKey = entityNameKey(name);
  if (!base || !nameKey || nameKey === base) return '';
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
