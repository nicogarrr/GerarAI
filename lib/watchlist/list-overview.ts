/**
 * Resumen de la lista de seguimiento y etiquetas contextuales de fila.
 *
 * Todo sale de datos que el monitor ya trae (valor justo publicable con su
 * procedencia, rango de 52 semanas por cierres propios, próxima fecha de
 * resultados): sin dato no hay conteo ni etiqueta, nunca se rellena un hueco
 * con otra cifra. La barra sobre/infravalorados es el patrón visual pedido;
 * la cifra con evidencia medida sigue siendo el puesto relativo
 * (lib/watchlist/value-rank.ts), que la página mantiene junto a la barra.
 */

import { rangeDistances } from './performance';
import { chartPriceUnit } from '@/lib/market/chart-price-units';

/** Lo mínimo del monitor que necesita el resumen (subconjunto estructural). */
export type ValuationMonitorLike = {
    fair_value: number | null;
    fair_value_publishable: boolean;
    fair_value_source: 'tesis' | 'motor' | 'motor_orientativo' | null;
    fair_value_label: string;
    valuation_side: 'infravalorada' | 'sobrevalorada' | null;
    currency?: string | null;
    fair_value_as_of?: string | null;
    fair_value_reason?: string | null;
} | null | undefined;

/**
 * Lectura de valor justo para la fila: publicable (tesis/motor), orientativa
 * (motor con datos reales pero no publicable: se enseña etiquetada como
 * inferida, nunca como cifra oficial ni escondida como «sin valoración») o
 * ausente (sin cifra: el motivo viaja para el title). El margen es el de
 * safetyMargin (lib/research/valuation-summary) sin importar ese módulo
 * (arrastra i18n a todas las rutas): misma banda 0,2x-5x y misma guarda de
 * divisa/unidad, sin porcentajes imposibles.
 */
function rowSafetyMargin(price: number | null, priceCurrency: string | null, value: number, valueCurrency: string | null): number | null {
    if (price === null || !Number.isFinite(price) || price <= 0) return null;
    const quoteUnit = chartPriceUnit(priceCurrency);
    const fairUnit = chartPriceUnit(valueCurrency);
    if (!quoteUnit || !fairUnit || fairUnit.divisor !== 1 || quoteUnit.currency !== fairUnit.currency) return null;
    const major = price / quoteUnit.divisor;
    const ratio = value / major;
    if (ratio < 0.2 * (1 - 1e-9) || ratio > 5 * (1 + 1e-9)) return null;
    // Margen ≤-100 % (valor ≤0,5x el precio) no es una cifra presentable ni
    // ordenable: fuera aquí, en la raíz, no solo tapado en la celda. La fila
    // enseña el múltiplo de cordura (ratio/sanity) en su lugar.
    if (ratio <= 0.5) return null;
    return (value - major) / value;
}
/** Valor/precio comparable (misma guarda de divisa/unidad), o null. */
function rowRatio(price: number | null, priceCurrency: string | null, value: number, valueCurrency: string | null): number | null {
    if (price === null || !Number.isFinite(price) || price <= 0) return null;
    const quoteUnit = chartPriceUnit(priceCurrency);
    const fairUnit = chartPriceUnit(valueCurrency);
    if (!quoteUnit || !fairUnit || fairUnit.divisor !== 1 || quoteUnit.currency !== fairUnit.currency) return null;
    return value / (price / quoteUnit.divisor);
}
export type FairValueSanity = 'ok' | 'review' | 'extreme' | 'unknown';

export type FairValueReading = {
    kind: 'publishable' | 'indicative' | 'none';
    value: number | null;
    currency: string | null;
    margin: number | null;
    /** Valor justo / precio comparable, o null sin precio/divisa comparable.
        Es la cifra de cordura que la fila enseña cuando se sale de banda:
        un múltiplo se lee de un vistazo, un margen ≤-100 % no. */
    ratio: number | null;
    /** Banda de cordura visible: 'review' desde 2x o hasta 0,5x el precio
        (ahí el margen ya es ≤-100 % o ≥+50 %), 'extreme' fuera de
        0,2x-5x (sin margen), 'unknown' sin ratio comparable. */
    sanity: FairValueSanity;
    /** Valor/precio fuera de la banda de cordura 0,2x-5x: la cifra se
        enseña como orientación con aviso, nunca con margen ni ordenando
        el ranking decisorio (margen null la manda al final). */
    extreme: boolean;
    source: 'tesis' | 'motor' | 'motor_orientativo' | null;
    label: string | null;
    asOf: string | null;
    reason: string | null;
};

export function fairValueReading(
    monitor: ValuationMonitorLike,
    price: number | null | undefined,
    priceCurrency: string | null | undefined,
): FairValueReading {
    const value = monitor && typeof monitor.fair_value === 'number'
        && Number.isFinite(monitor.fair_value) && monitor.fair_value > 0
        ? monitor.fair_value : null;
    if (!monitor || value === null) {
        return {
            kind: 'none', value: null, currency: monitor?.currency ?? null, margin: null, ratio: null, sanity: 'unknown', extreme: false,
            source: monitor?.fair_value_source ?? null, label: monitor?.fair_value_label ?? null,
            asOf: monitor?.fair_value_as_of ?? null, reason: monitor?.fair_value_reason ?? null,
        };
    }
    const currency = monitor.currency ?? priceCurrency ?? null;
    const comparableMargin = rowSafetyMargin(price ?? null, priceCurrency ?? null, value, currency);
    const ratio = rowRatio(price ?? null, priceCurrency ?? null, value, currency);
    const extreme = ratio !== null && (ratio < 0.2 * (1 - 1e-9) || ratio > 5 * (1 + 1e-9));
    return {
        kind: monitor.fair_value_publishable ? 'publishable' : 'indicative',
        value,
        currency,
        // No publicable = sin margen decisorio (misma regla que
        // safetyMargin en Investigación); la cifra orientativa se queda
        // etiquetada, el porcentaje derivado no.
        margin: monitor.fair_value_publishable ? comparableMargin : null,
        ratio,
        sanity: ratio === null ? 'unknown' : extreme ? 'extreme' : ratio >= 2 || ratio <= 0.5 ? 'review' : 'ok',
        extreme,
        source: monitor.fair_value_source,
        label: monitor.fair_value_label,
        asOf: monitor.fair_value_as_of ?? null,
        reason: monitor.fair_value_reason ?? null,
    };
}

export type ValuationBreakdown = {
    /** Instrumentos de la lista que entran en el resumen. */
    total: number;
    /** Precio por encima del valor justo publicable. */
    overvalued: number;
    /** Precio por debajo del valor justo publicable. */
    undervalued: number;
    /** Valor orientativo del motor (inferido, no publicable): segmento propio. */
    indicative: number;
    /** Valor justo publicable sin lado comparable (p. ej. sin precio): hay
        cifra en la fila, pero no entra en sobre/infravalorados. */
    valuedNoSide: number;
    /** Sin valor justo: se declara, no se reparte. */
    unrated: number;
    /** Con cifra de valor justo en la fila (publicable u orientativa):
        numerador de la cobertura que la página declara una sola vez. */
    covered: number;
    /** Procedencia de los valorados: tesis publicada frente a motor. */
    byThesis: number;
    byEngine: number;
    /** Etiquetas de procedencia presentes entre los valorados (OFICIAL/INFERIDO…). */
    labels: string[];
    /** Por qué no hay valor justo, agrupado por el motivo exacto del backend
        (reason null = el monitor no trajo motivo: se declara, no se inventa).
        Ordenado de más a menos frecuente; suma = unrated. */
    unratedReasons: Array<{ reason: string | null; count: number }>;
};

/**
 * Conteos sobre/infravalorados SOLO con valor justo publicable y lado
 * declarado por el backend. El orientativo (cifra real del motor, no
 * publicable) va en su propio segmento inferido: ni se mezcla con el
 * publicable ni se declara «sin valoración» teniendo cifra en la fila.
 */
export function valuationBreakdown(monitors: readonly ValuationMonitorLike[]): ValuationBreakdown {
    const breakdown: ValuationBreakdown = {
        total: monitors.length,
        overvalued: 0,
        undervalued: 0,
        indicative: 0,
        valuedNoSide: 0,
        unrated: 0,
        covered: 0,
        byThesis: 0,
        byEngine: 0,
        labels: [],
        unratedReasons: [],
    };
    const reasonCounts = new Map<string | null, number>();
    for (const monitor of monitors) {
        const rated = !!monitor
            && monitor.fair_value_publishable
            && typeof monitor.fair_value === 'number'
            && Number.isFinite(monitor.fair_value)
            && monitor.fair_value > 0
            && (monitor.valuation_side === 'infravalorada' || monitor.valuation_side === 'sobrevalorada');
        if (!rated) {
            // Orientativo con cifra real del motor: no es «sin valoración»,
            // es valoración inferida y la barra lo declara como tal. Solo
            // entra en sobre/infravalorados el publicable con lado. El
            // publicable sin lado comparable también tiene cifra en la fila:
            // cuenta en la cobertura y en su segmento, nunca como
            // «sin valoración» (la suma de segmentos debe dar el total).
            const hasFigure = !!monitor
                && typeof monitor.fair_value === 'number'
                && Number.isFinite(monitor.fair_value)
                && monitor.fair_value > 0;
            if (hasFigure && monitor && !monitor.fair_value_publishable) breakdown.indicative += 1;
            else if (hasFigure) breakdown.valuedNoSide += 1;
            else {
                breakdown.unrated += 1;
                const reason = monitor?.fair_value_reason?.trim() || null;
                reasonCounts.set(reason, (reasonCounts.get(reason) ?? 0) + 1);
            }
            continue;
        }
        if (monitor.valuation_side === 'sobrevalorada') breakdown.overvalued += 1;
        else breakdown.undervalued += 1;
        if (monitor.fair_value_source === 'tesis') breakdown.byThesis += 1;
        else breakdown.byEngine += 1;
        const label = monitor.fair_value_label?.trim();
        if (label && !breakdown.labels.includes(label)) breakdown.labels.push(label);
    }
    breakdown.covered = breakdown.overvalued + breakdown.undervalued
        + breakdown.indicative + breakdown.valuedNoSide;
    breakdown.unratedReasons = [...reasonCounts.entries()]
        .map(([reason, count]) => ({ reason, count }))
        .sort((a, b) => b.count - a.count || (a.reason ?? '').localeCompare(b.reason ?? ''));
    return breakdown;
}

/** Umbral «cerca del extremo» de 52 semanas, el mismo que ya usaba el badge de mínimo. */
export const NEAR_52W_THRESHOLD_PCT = 2;
/** Ventana de la etiqueta «resultados próximos». */
export const EARNINGS_SOON_DAYS = 7;

export type ContextualTag =
    | { kind: 'near-low-52w' }
    | { kind: 'near-high-52w' }
    | { kind: 'earnings-soon'; days: number };

/** Días naturales entre dos fechas ISO (YYYY-MM-DD); null si alguna no parsea. */
export function daysUntil(dateIso: string | null | undefined, todayIso: string): number | null {
    if (!dateIso) return null;
    const target = Date.parse(`${dateIso.slice(0, 10)}T00:00:00Z`);
    const today = Date.parse(`${todayIso.slice(0, 10)}T00:00:00Z`);
    if (!Number.isFinite(target) || !Number.isFinite(today)) return null;
    return Math.round((target - today) / 86_400_000);
}

/**
 * Etiquetas derivadas de datos reales de la fila: cerca del mínimo/máximo de
 * 52 semanas (solo con historial suficiente, que decide el llamador con
 * has52WeekRangeHistory) y resultados en ≤7 días. Sin precio, sin rango o
 * sin fecha no sale etiqueta alguna.
 */
export function contextualTags(input: {
    price: number | null | undefined;
    low52w: number | null | undefined;
    high52w: number | null | undefined;
    has52wHistory: boolean;
    nextEarningsDate: string | null | undefined;
    todayIso: string;
}): ContextualTag[] {
    const tags: ContextualTag[] = [];
    if (input.has52wHistory) {
        const distance = rangeDistances(input.price, input.low52w, input.high52w);
        if (distance.fromLowPct !== null && distance.fromLowPct <= NEAR_52W_THRESHOLD_PCT) {
            tags.push({ kind: 'near-low-52w' });
        }
        if (distance.fromHighPct !== null && distance.fromHighPct >= -NEAR_52W_THRESHOLD_PCT) {
            tags.push({ kind: 'near-high-52w' });
        }
    }
    const days = daysUntil(input.nextEarningsDate, input.todayIso);
    if (days !== null && days >= 0 && days <= EARNINGS_SOON_DAYS) {
        tags.push({ kind: 'earnings-soon', days });
    }
    return tags;
}
