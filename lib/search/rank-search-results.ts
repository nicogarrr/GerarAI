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
