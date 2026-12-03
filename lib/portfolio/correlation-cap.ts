/**
 * Tope de las matrices de correlación de /portfolio/intelligence.
 *
 * Una matriz N×N pinta N² celdas: con 100 posiciones son 10.000 por matriz
 * (y la página pinta dos). Por encima de 25×25 tampoco se lee. El tope es de
 * legibilidad y de coste cuadrático; el N máximo realista de carteras es
 * [sin medir] (datos privados del usuario).
 */
export const CORRELATION_MATRIX_CAP = 25;

/**
 * Índices (en el orden original) de las `cap` posiciones de mayor peso.
 * La MISMA selección sirve para filas y columnas: es una submatriz, no dos
 * recortes independientes. Peso por valor absoluto (una corta pesa por su
 * tamaño); sin peso conocido (null/undefined/NaN) cuenta -1, por debajo de un
 * cero real. Los empates conservan el orden de llegada.
 */
export function topWeightIndices(weights: ReadonlyArray<number | null | undefined>, cap: number = CORRELATION_MATRIX_CAP): number[] {
  const all = weights.map((_, i) => i);
  if (weights.length <= cap) return all;
  const key = (i: number) => {
    const w = weights[i];
    return typeof w === 'number' && Number.isFinite(w) ? Math.abs(w) : -1;
  };
  return all
    .sort((a, b) => key(b) - key(a) || a - b)
    .slice(0, cap)
    .sort((a, b) => a - b);
}
