/**
 * Cálculos de la lista de seguimiento que no dependen de ninguna fuente
 * nueva: distancia al rango de 52 semanas y potencial frente al objetivo de
 * analistas. Todo devuelve null sin base verificable; la UI pinta N/D y el
 * detalle en el title/aria-label. Nunca se completa un hueco con otra cifra.
 */

import { chartPriceUnit } from '@/lib/market/chart-price-units';

function positive(value: number | null | undefined): value is number {
    return typeof value === 'number' && Number.isFinite(value) && value > 0;
}

/** Rentabilidad ya calculada por el backend; null/NaN se pintan como N/D.
 *  Por debajo de -100 % es imposible en una posición larga (error de
 *  unidad/split en origen): N/D antes que un «-150 %» que se lee como dato. */
export function periodReturnPct(value: number | null | undefined): number | null {
    return typeof value === 'number' && Number.isFinite(value) && value >= -100 ? value : null;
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
    // Fuera de la banda 0,2x-5x del rango el precio no es comparable con los
    // extremos (unidad mezclada peniques/libras, split sin ajustar): N/D
    // antes que un «-99,1 % desde el máximo» que se lee como dato.
    if (price < low / 5 || price > high * 5) return empty;
    const positionPct = high === low ? 100 : ((price - low) / (high - low)) * 100;
    return {
        fromHighPct: (price / high - 1) * 100,
        fromLowPct: (price / low - 1) * 100,
        positionPct: Math.min(100, Math.max(0, positionPct)),
    };
}

/** Potencial al objetivo: (objetivo − precio) / precio, en puntos porcentuales.
 *  Misma banda de cordura que el valor justo de la fila (0,2x-5x, ver
 *  fairValueReading): fuera de ella el % casi siempre delata una unidad
 *  mezclada (peniques/libras, ADR/listado) y se suprime; la cifra del
 *  objetivo se capa (>5×/<0,2×), sin un «+9.900 %» al lado. */
/** Lado del extremo objetivo/precio fuera de 0,2x-5x, o null dentro/sin
 *  base comparable: la línea capa el titular a «>5×» / «<0,2×» en vez de
 *  pintar la media precisa (unidad mezclada) como si fuera fiable. */
export function analystTargetExtremeSide(
    target: number | null | undefined,
    price: number | null | undefined,
): 'above' | 'below' | null {
    if (!positive(target) || !positive(price)) return null;
    const ratio = target / price;
    if (ratio > 5 * (1 + 1e-9)) return 'above';
    if (ratio < 0.2 * (1 - 1e-9)) return 'below';
    return null;
}

export function analystUpsidePct(
    target: number | null | undefined,
    price: number | null | undefined,
): number | null {
    if (!positive(target) || !positive(price)) return null;
    const ratio = target / price;
    if (ratio < 0.2 * (1 - 1e-9) || ratio > 5 * (1 + 1e-9)) return null;
    return (ratio - 1) * 100;
}

/**
 * Mínimo y máximo de 52 semanas en la MISMA unidad que el precio de la fila.
 * El monitor del backend manda los extremos en la unidad del listado (Londres:
 * «GBX», peniques) y la fila lleva el precio ya en la unidad mayor (GBP):
 * compararlos tal cual daba -99,1 % en CGEO.L (45,15 frente a 5.020).
 * Sin unidad declarada se mantiene el comportamiento de siempre (misma unidad
 * que el precio). Si las divisas difieren, o hay subunidad sin divisa de fila
 * para anclarla, no hay base verificable: null y la UI pinta N/D.
 */
export function rangeInPriceUnit(
    low: number | null | undefined,
    high: number | null | undefined,
    rangeCurrency: string | null | undefined,
    priceCurrency: string | null | undefined,
): { low: number | null; high: number | null } {
    if (!rangeCurrency) return { low: low ?? null, high: high ?? null };
    const range = chartPriceUnit(rangeCurrency);
    if (!range) return { low: null, high: null };
    const price = priceCurrency ? chartPriceUnit(priceCurrency) : null;
    if (!price) return range.divisor === 1 ? { low: low ?? null, high: high ?? null } : { low: null, high: null };
    if (price.currency !== range.currency) return { low: null, high: null };
    const factor = price.divisor / range.divisor;
    const scale = (value: number | null | undefined) => (typeof value === 'number' && Number.isFinite(value) ? value * factor : null);
    return { low: scale(low), high: scale(high) };
}

/** Prefer N/D unless the monitor has both adequate sampling and a comparable
 *  endpoint near the 1Y anchor. That endpoint is verified by the backend's
 *  1Y-return calculation (including split and currency checks), not guessed
 *  from the close count or the dates of the two extrema. */
export function has52WeekRangeHistory(monitor: { low_52w_sessions: number; change_1y_pct?: number | null } | null | undefined): boolean {
    return !!monitor && Number.isFinite(monitor.low_52w_sessions) && monitor.low_52w_sessions >= 200
        && periodReturnPct(monitor.change_1y_pct) !== null;
}
