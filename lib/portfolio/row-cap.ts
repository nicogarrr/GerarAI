/**
 * Tope de filas de las tablas lineales de /portfolio/intelligence
 * (contribución y atribución: una fila por posición).
 *
 * Vista acotada: las `cap` filas de mayor magnitud (valor absoluto de `key`),
 * sin dato (null/undefined/NaN) = -1, por debajo de un cero real aunque se
 * declare antes; empates en orden de llegada. Vista completa: el orden tal
 * como llegó. El N máximo realista de carteras es [sin medir] (datos privados).
 */
export const PORTFOLIO_ROWS_CAP = 50;

export function capRowsByMagnitude<T>(
  rows: readonly T[],
  key: (row: T) => number | null | undefined,
  expanded: boolean,
  cap: number = PORTFOLIO_ROWS_CAP,
): { rows: T[]; capped: boolean; total: number } {
  if (expanded || rows.length <= cap) return { rows: [...rows], capped: false, total: rows.length };
  const magnitude = (row: T) => {
    const v = key(row);
    return typeof v === 'number' && Number.isFinite(v) ? Math.abs(v) : -1;
  };
  const sorted = rows.map((row, i) => ({ row, i, m: magnitude(row) })).sort((a, b) => b.m - a.m || a.i - b.i);
  return { rows: sorted.slice(0, cap).map((x) => x.row), capped: true, total: rows.length };
}
