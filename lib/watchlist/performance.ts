/**
 * Cálculos de la lista de seguimiento que no dependen de ninguna fuente
 * nueva: distancia al rango de 52 semanas y potencial frente al objetivo de
 * analistas. Todo devuelve null sin base verificable; la UI pinta N/D y el
 * detalle en el title/aria-label. Nunca se completa un hueco con otra cifra.
 */

function positive(value: number | null | undefined): value is number {
    return typeof value === 'number' && Number.isFinite(value) && value > 0;
}

/** Rentabilidad ya calculada por el backend; null/NaN se pintan como N/D. */
export function periodReturnPct(value: number | null | undefined): number | null {
    return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

export type RangeDistances = {
    /** % respecto al máximo de 52 semanas (0 = en el máximo; negativo = por debajo). */
    fromHighPct: number | null;
    /** % respecto al mínimo de 52 semanas (0 = en el mínimo; positivo = por encima). */
    fromLowPct: number | null;
    /** Posición dentro del rango, 0 (mínimo) a 100 (máximo). */
    positionPct: number | null;
};

/** Distancias al rango de 52 semanas con el precio de la fila. */
export function rangeDistances(
    price: number | null | undefined,
    low: number | null | undefined,
    high: number | null | undefined,
): RangeDistances {
    const empty: RangeDistances = { fromHighPct: null, fromLowPct: null, positionPct: null };
    if (!positive(price) || !positive(low) || !positive(high) || high < low) return empty;
    const positionPct = high === low ? 100 : ((price - low) / (high - low)) * 100;
    return {
        fromHighPct: (price / high - 1) * 100,
        fromLowPct: (price / low - 1) * 100,
        positionPct: Math.min(100, Math.max(0, positionPct)),
    };
}

/** Potencial al objetivo: (objetivo − precio) / precio, en puntos porcentuales. */
export function analystUpsidePct(
    target: number | null | undefined,
    price: number | null | undefined,
): number | null {
    if (!positive(target) || !positive(price)) return null;
    return (target / price - 1) * 100;
}
