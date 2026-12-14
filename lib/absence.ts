/**
 * Token único y discreto de ausencia para las superficies densas
 * (cartera, posiciones, watchlist y tarjetas de valoración).
 *
 * Antes cada celda sin dato gritaba «N/D» en el mismo peso visual que una
 * cifra real: una primera página con decenas de N/D se leía como un error,
 * no como «esto no consta». El guion dice lo mismo sin competir con los
 * datos; el motivo de la ausencia sigue viviendo en el title/aria-label de
 * la celda o en la leyenda única de la página, nunca se pierde.
 *
 * No sustituye a `common.na` en Patrimonio ni en impuestos/calendario,
 * donde el «N/D» explícito es la declaración que el usuario revisa.
 */
export const ABSENCE_TOKEN = '—';

/**
 * ¿La mayoría de las filas no tiene este dato? Una columna así es ruido:
 * se oculta entera (cabecera y celdas) en vez de pintar una fila de
 * guiones. Con menos de `minRows` filas no se oculta nada: en una lista
 * corta el hueco se ve y la columna puede llenarse al llegar el dato.
 */
export function majorityMissing(values: readonly unknown[], minRows = 3): boolean {
  if (values.length < minRows) return false;
  const missing = values.filter(
    (value) => value === null || value === undefined || (typeof value === 'number' && !Number.isFinite(value)),
  ).length;
  return missing * 2 > values.length;
}
