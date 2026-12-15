/**
 * Buscador dentro de la tabla «Empresas» del screener (?q=).
 *
 * Filtra SOLO las filas ya cargadas del sector (la página lo declara):
 * ticker o nombre, sin acentos ni mayúsculas, y cada palabra escrita
 * debe aparecer (buscar «banco sant» encuentra «Banco Santander»).
 * Puro y sin I/O para probarlo sin mocks.
 */
export type SearchableCompanyRow = { symbol: string; name: string };

function normalize(value: string): string {
  return value
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .trim();
}

export function filterCompanyRows<T extends SearchableCompanyRow>(
  rows: readonly T[],
  query: string,
): T[] {
  const terms = normalize(query).split(/\s+/).filter(Boolean);
  if (!terms.length) return [...rows];
  return rows.filter((row) => {
    const haystack = normalize(`${row.symbol} ${row.name}`);
    return terms.every((term) => haystack.includes(term));
  });
}
