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
 * devolver el mismo símbolo dos veces —también con distinta capitalización—
 * y la paleta lo pintaba dos veces, inflaba la cuenta «Empresas (n)» y
 * repetía la key de React. Se conserva la primera aparición (el orden ya
 * trae la relevancia/prioridad aplicada) y se descartan filas sin símbolo,
 * que no pueden abrir ninguna ficha.
 */
export function dedupeStocksBySymbol<T extends { symbol: string }>(stocks: readonly T[]): T[] {
  const seen = new Set<string>();
  const out: T[] = [];
  for (const stock of stocks) {
    const symbol = stock.symbol.trim().toUpperCase();
    if (!symbol || seen.has(symbol)) continue;
    seen.add(symbol);
    out.push(stock);
  }
  return out;
}
