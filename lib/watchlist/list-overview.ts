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

/** Lo mínimo del monitor que necesita el resumen (subconjunto estructural). */
export type ValuationMonitorLike = {
    fair_value: number | null;
    fair_value_publishable: boolean;
    fair_value_source: 'tesis' | 'motor' | 'motor_orientativo' | null;
    fair_value_label: string;
    valuation_side: 'infravalorada' | 'sobrevalorada' | null;
} | null | undefined;

export type ValuationBreakdown = {
    /** Instrumentos de la lista que entran en el resumen. */
    total: number;
    /** Precio por encima del valor justo publicable. */
    overvalued: number;
    /** Precio por debajo del valor justo publicable. */
    undervalued: number;
    /** Sin valor justo publicable (o sin lado): se declara, no se reparte. */
    unrated: number;
    /** Procedencia de los valorados: tesis publicada frente a motor. */
    byThesis: number;
    byEngine: number;
    /** Etiquetas de procedencia presentes entre los valorados (OFICIAL/INFERIDO…). */
    labels: string[];
};

/**
 * Conteos sobre/infravalorados SOLO con valor justo publicable y lado
 * declarado por el backend. Un valor justo no publicable (orientativo o sin
 * base) cuenta como «sin valoración»: pintar la barra con él daría una
 * precisión que el dato no tiene.
 */
export function valuationBreakdown(monitors: readonly ValuationMonitorLike[]): ValuationBreakdown {
    const breakdown: ValuationBreakdown = {
        total: monitors.length,
        overvalued: 0,
        undervalued: 0,
        unrated: 0,
        byThesis: 0,
        byEngine: 0,
        labels: [],
    };
    for (const monitor of monitors) {
        const rated = !!monitor
            && monitor.fair_value_publishable
            && typeof monitor.fair_value === 'number'
            && Number.isFinite(monitor.fair_value)
            && monitor.fair_value > 0
            && (monitor.valuation_side === 'infravalorada' || monitor.valuation_side === 'sobrevalorada');
        if (!rated) {
            breakdown.unrated += 1;
            continue;
        }
        if (monitor.valuation_side === 'sobrevalorada') breakdown.overvalued += 1;
        else breakdown.undervalued += 1;
        if (monitor.fair_value_source === 'tesis') breakdown.byThesis += 1;
        else breakdown.byEngine += 1;
        const label = monitor.fair_value_label?.trim();
        if (label && !breakdown.labels.includes(label)) breakdown.labels.push(label);
    }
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
