/**
 * Ordenación de la tabla «Explorar acciones» (A21 escritorio).
 *
 * El backend devuelve las 25 empresas del sector en su orden (oportunidad)
 * y la tabla no decía ni por qué iba cada una donde iba ni dejaba reordenar:
 * en escritorio, mirar «las que más caen hoy» o «las más grandes» exigía
 * leer las 25 filas. Esto ordena SOLO las filas mostradas (la página lo
 * declara junto a la tabla); el orden por defecto sigue siendo el del
 * backend, sin parámetro en la URL.
 */

export type ExploreSortKey = 'ticker' | 'precio' | 'cambio' | 'cap';
export type ExploreSortDir = 'asc' | 'desc';

export type ExploreSortableRow = {
  symbol: string;
  price: number | null | undefined;
  changePercent: number | null | undefined;
  marketCap: number | null | undefined;
};

const SORT_KEYS: readonly ExploreSortKey[] = ['ticker', 'precio', 'cambio', 'cap'];

/** Lee `?orden=`/`?dir=` sin fiarse: valor desconocido = orden del backend. */
export function parseExploreSort(
  orden: string | string[] | undefined,
  dir: string | string[] | undefined,
): { key: ExploreSortKey; dir: ExploreSortDir } | null {
  const key = typeof orden === 'string' ? orden : undefined;
  if (!key || !SORT_KEYS.includes(key as ExploreSortKey)) return null;
  return { key: key as ExploreSortKey, dir: dir === 'asc' ? 'asc' : 'desc' };
}

function sortValue(row: ExploreSortableRow, key: ExploreSortKey): number | null {
  const value = key === 'precio' ? row.price : key === 'cambio' ? row.changePercent : row.marketCap;
  if (typeof value !== 'number' || !Number.isFinite(value)) return null;
  // Imposible = sin dato, no extremo: un precio/cap <= 0 no es «lo más
  // barato» y una caída < -100 % no existe; ordenarlos como cifra real
  // los ponía primeros en asc contradiciendo su celda N/D.
  if (key === 'cambio') return value >= -100 ? value : null;
  return value > 0 ? value : null;
}

/**
 * Copia ordenada; las filas sin dato van SIEMPRE al final, suba o baje el
 * orden (un N/D no es un cero ni un infinito). Empates: orden original.
 */
export function sortExploreRows<T extends ExploreSortableRow>(
  rows: readonly T[],
  sort: { key: ExploreSortKey; dir: ExploreSortDir } | null,
): T[] {
  if (!sort) return [...rows];
  const factor = sort.dir === 'asc' ? 1 : -1;
  return rows
    .map((row, index) => ({ row, index }))
    .sort((a, b) => {
      if (sort.key === 'ticker') {
        const cmp = a.row.symbol.localeCompare(b.row.symbol);
        return cmp !== 0 ? cmp * factor : a.index - b.index;
      }
      const va = sortValue(a.row, sort.key);
      const vb = sortValue(b.row, sort.key);
      if (va === null && vb === null) return a.index - b.index;
      if (va === null) return 1;
      if (vb === null) return -1;
      return va !== vb ? (va - vb) * factor : a.index - b.index;
    })
    .map(({ row }) => row);
}

/** URL de cabecera: misma columna alterna dirección; otra empieza en desc
 *  (ticker en asc, que es como se busca una empresa por nombre). */
export function exploreSortHref(
  sector: string,
  current: { key: ExploreSortKey; dir: ExploreSortDir } | null,
  key: ExploreSortKey,
): string {
  const dir: ExploreSortDir = current?.key === key
    ? (current.dir === 'desc' ? 'asc' : 'desc')
    : (key === 'ticker' ? 'asc' : 'desc');
  const params = new URLSearchParams({ sector, orden: key, dir });
  return `/screener?${params.toString()}`;
}
