/**
 * Orden final de las filas de la watchlist una vez cotizadas.
 *
 * - «added» (por defecto): con streaming (decisión de diseño, 2026-11-14)
 *   la página pinta
 *   en el orden del backend (recientes primero) desde el primer byte y cada
 *   fila se repinta EN EL SITIO cuando llega su cotización: una fila sin
 *   precio YA NO se hunde al final. Reordenar tras el pintado movería filas
 *   bajo el dedo en móvil (cambio de layout y toques erróneos). El hundido
 *   de N/D de abajo solo aplica cuando las filas llegan ya resueltas.
 * - «added» con filas resueltas (p. ej. ruta con orden por métrica):
 *   respeta el orden del backend y solo hunde al final las filas sin precio.
 * - «symbol»: los items ya llegan ordenados alfabéticamente; aquí NO se toca
 *   el orden, para que una fila sin precio no rompa el alfabeto.
 * - Métricas: ordena por el valor y deja los N/D siempre al final, en
 *   cualquier dirección.
 *
 * Los empates de métrica (y los N/D entre sí) se desempatan por símbolo:
 * el orden final no depende del orden de entrada, que entre recargas
 * podía cambiar (partición inicial, paginación) y movía filas empatadas
 * de una página a otra sin cambiar ningún dato.
 */
/** Partición estable «con datos primero»: las filas con valoración/dato
 *  conservan su orden relativo y las sin datos se agrupan al final, también
 *  entre páginas (móvil 14-dic: primeras filas «sin datos» con 29/55
 *  valoradas detrás). Se aplica ANTES del primer pintado, nunca reordena
 *  tras pintar (movería filas bajo el dedo). */
export function partitionWatchlistByData<T>(rows: readonly T[], hasData: (row: T) => boolean): T[] {
    const withData: T[] = [];
    const withoutData: T[] = [];
    for (const row of rows) (hasData(row) ? withData : withoutData).push(row);
    return [...withData, ...withoutData];
}

export type WatchlistRowSort = 'added' | 'symbol' | 'price' | 'fairValue' | 'change' | 'ret1m' | 'ret1y' | 'range52w' | 'marketCap' | 'pe' | 'earnings';

export function sortWatchlistRows<T extends { price: number | null; symbol?: string }>(
    rows: readonly T[],
    sort: WatchlistRowSort,
    dir: 'asc' | 'desc',
    metricValue: (row: T) => number | string | null,
): T[] {
    if (sort === 'symbol') return [...rows];
    if (sort === 'added') {
        // Precio no finito o no positivo = sin cotización (la celda pinta
        // N/D y la tarjeta DCA «—»): se hunde igual que el null.
        const missing = (row: T) => !(typeof row.price === 'number' && Number.isFinite(row.price) && row.price > 0);
        return [...rows].sort((a, b) => Number(missing(a)) - Number(missing(b)));
    }
    return [...rows].sort((a, b) => {
        const va = metricValue(a);
        const vb = metricValue(b);
        // NaN/Infinity no es un dato ordenable: compararlo devolvía NaN y
        // el orden quedaba arbitrario en vez de hundirlo con los N/D.
        const aMissing = va === null || (typeof va === 'number' && !Number.isFinite(va));
        const bMissing = vb === null || (typeof vb === 'number' && !Number.isFinite(vb));
        const bySymbol = (a.symbol ?? '').localeCompare(b.symbol ?? '')
            || ((a.symbol ?? '') < (b.symbol ?? '') ? -1 : (a.symbol ?? '') > (b.symbol ?? '') ? 1 : 0);
        if (aMissing && bMissing) return bySymbol;
        if (aMissing) return 1;
        if (bMissing) return -1;
        const cmp = typeof va === 'string' && typeof vb === 'string' ? va.localeCompare(vb) : Number(va) - Number(vb);
        return (dir === 'asc' ? cmp : -cmp) || bySymbol;
    });
}
