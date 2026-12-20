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
import type { TranslationKey } from '@/lib/i18n/t';
import type { Locale } from '@/lib/i18n/locale';
import { translateMessage } from '@/lib/i18n/translate';
import { valuationSummaryText } from '@/lib/research/valuation-copy';
import { FAIR_VALUE_RATIO_BAND, fairValueBand, isExtremeNonPublishable } from '@/lib/research/valuation-calibration';
import { chartPriceUnit } from '@/lib/market/chart-price-units';
import { valueRankKey, valueRankSummary, type ValueRank } from './value-rank';

/** Lo mínimo del monitor que necesita el resumen (subconjunto estructural). */
export type ValuationMonitorLike = {
    fair_value: number | null;
    fair_value_publishable: boolean;
    fair_value_source: 'tesis' | 'motor' | 'motor_orientativo' | null;
    fair_value_label: string;
    valuation_side: 'infravalorada' | 'sobrevalorada' | null;
    currency?: string | null;
    /** Divisa declarada del valor justo (backend `fair_value_currency`):
        manda sobre `currency` (divisa de la empresa/cotización); sin ella
        un valor en otra divisa se comparaba y pintaba como si fuera la
        de la fila. */
    fair_value_currency?: string | null;
    fair_value_as_of?: string | null;
    fair_value_reason?: string | null;
    /** Último cierre propio con el que el backend calculó valuation_side.
        La cabecera lo usa para aplicar la MISMA banda 0,2x-5x que la fila:
        sin él, un extremo con lado heredado contaba como sobre/infravalorado
        mientras su fila decía «fuera de banda, sin margen». */
    last_close?: number | null;
    /** Valor justo caducado (misma puerta que la tarjeta: sin margen actual
        ni juicio sobre/infra, aunque la cifra siga visible con su fecha). */
    fair_value_stale?: boolean | null;
    /** Valor justo / precio comparable ya calculado por el backend, si lo
        trae: manda sobre last_close porque ya resolvió divisa/unidad. */
    fair_value_ratio?: number | null;
    /** Puesto relativo que trae el monitor; solo cuenta si la lectura
        visible de esta misma fila lo sostiene (canonicalValueRank). */
    valuation_rank?: ValueRank | null;
} | null | undefined;

/**
 * Lectura de valor justo para la fila: publicable (tesis/motor), orientativa
 * (motor con datos reales pero no publicable: se enseña etiquetada como
 * inferida, nunca como cifra oficial ni escondida como «sin valoración») o
 * ausente (sin cifra: el motivo viaja para el title). El margen es el de
 * safetyMargin (lib/research/valuation-summary) sin importar toda la tarjeta: misma banda 0,2x-5x y misma guarda de
 * divisa/unidad, sin porcentajes imposibles.
 */
function rowSafetyMargin(price: number | null, priceCurrency: string | null, value: number, valueCurrency: string | null): number | null {
    if (price === null || !Number.isFinite(price) || price <= 0) return null;
    const quoteUnit = chartPriceUnit(priceCurrency);
    const fairUnit = chartPriceUnit(valueCurrency);
    if (!quoteUnit || !fairUnit || fairUnit.divisor !== 1 || quoteUnit.currency !== fairUnit.currency) return null;
    const major = price / quoteUnit.divisor;
    const ratio = value / major;
    if (ratio < FAIR_VALUE_RATIO_BAND.min * (1 - 1e-9) || ratio > FAIR_VALUE_RATIO_BAND.max * (1 + 1e-9)) return null;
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

/** Lado del extremo fuera de la banda de cordura 0,2x-5x, o null dentro.
 *  La fila capa el titular a «>5x» / «<0,2x»: un 12,5x o un 0,08x preciso
 *  se lee como cifra fiable y no lo es (auditoría 15-dic-2026). El bruto
 *  preciso no va tampoco en title ni en texto para lector de pantalla:
 *  la incertidumbre se declara con el aviso de banda, no con la cifra. */
export function extremeRatioSide(ratio: number | null | undefined): 'above' | 'below' | null {
    if (typeof ratio !== 'number' || !Number.isFinite(ratio) || ratio <= 0) return null;
    if (ratio > 5 * (1 + 1e-9)) return 'above';
    if (ratio < 0.2 * (1 - 1e-9)) return 'below';
    return null;
}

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
    /** Extremo no publicable en cuarentena: sin cifra ni ratio, con motivo.
        Dentro de banda el orientativo sigue visible etiquetado. */
    quarantined: boolean;
    /** Cifra caducada: visible con fecha, sin margen ni juicio decisorio. */
    stale: boolean;
    source: 'tesis' | 'motor' | 'motor_orientativo' | null;
    label: string | null;
    asOf: string | null;
    reason: string | null;
};

/**
 * Motivo visible del valor justo: la prosa del backend pasa tal cual, pero
 * un código interno suelto (`not_publishable`, `insufficient_data`…) nunca
 * se pinta como si fuera la explicación (retest 15-dic: códigos crudos en
 * pantalla). Código conocido -> frase llana; desconocido -> motivo
 * genérico honesto, sin inventar la causa.
 */
const FAIR_VALUE_REASON_CODES: Record<string, TranslationKey> = {
    not_publishable: 'researchShared.valuationSummary.fairValueReasons.notPublishable',
    valuation_not_publishable: 'researchShared.valuationSummary.fairValueReasons.notPublishable',
    thesis_not_publishable: 'researchShared.valuationSummary.fairValueReasons.thesisNotPublishable',
    model_not_publishable: 'researchShared.valuationSummary.fairValueReasons.modelNotPublishable',
    insufficient_data: 'researchShared.valuationSummary.fairValueReasons.insufficientData',
    no_thesis: 'researchShared.valuationSummary.fairValueReasons.noThesis',
    thesis_not_published: 'researchShared.valuationSummary.fairValueReasons.unpublishedThesis',
    stale: 'researchShared.valuationSummary.fairValueReasons.stale',
    stale_fair_value: 'researchShared.valuationSummary.fairValueReasons.stale',
    no_fair_value: 'researchShared.valuationSummary.fairValueReasons.notCalculated',
    no_company_record: 'researchShared.valuationSummary.fairValueReasons.noCompanyRecord',
    currency_mismatch: 'researchShared.valuationSummary.fairValueReasons.currencyMismatch',
};

export function humanFairValueReason(reason: string | null | undefined, locale: Locale = 'es'): string | null {
    const text = typeof reason === 'string' ? reason.trim() : '';
    if (!text) return null;
    const code = text.toLowerCase();
    if (/^(?:timeout|timeouterror|request_timeout|monitor_request_timeout)(?:$|:)/.test(code)) {
        return translateMessage(locale, 'researchShared.valuationSummary.fairValueReasons.timeout');
    }
    const tokens = code.split(/\s*[,;|·]\s*/);
    if (Object.hasOwn(FAIR_VALUE_REASON_CODES, code) || /^[a-z][a-z0-9_]*$/.test(text)
        || (tokens.every((token) => /^[a-z][a-z0-9_]*$/.test(token)) && (tokens.length > 1 || code.includes('_')))) {
        const labels = tokens.map((token) => translateMessage(locale, Object.hasOwn(FAIR_VALUE_REASON_CODES, token)
            ? FAIR_VALUE_REASON_CODES[token]
            : 'researchShared.valuationSummary.fairValueReasons.unavailable'));
        return [...new Set(labels)].join(' · ');
    }
    return valuationSummaryText(text, locale);
}

export function fairValueReading(
    monitor: ValuationMonitorLike,
    price: number | null | undefined,
    priceCurrency: string | null | undefined,
    locale: Locale = 'es',
): FairValueReading {
    const label = monitor?.fair_value_label ? valuationSummaryText(monitor.fair_value_label, locale) : null;
    const value = monitor && typeof monitor.fair_value === 'number'
        && Number.isFinite(monitor.fair_value) && monitor.fair_value > 0
        ? monitor.fair_value : null;
    if (!monitor || value === null) {
        return {
            kind: 'none', value: null, currency: monitor?.currency ?? null, margin: null, ratio: null, sanity: 'unknown', extreme: false, quarantined: false, stale: monitor?.fair_value_stale === true,
            source: monitor?.fair_value_source ?? null, label,
            asOf: monitor?.fair_value_as_of ?? null, reason: humanFairValueReason(monitor?.fair_value_reason, locale),
        };
    }
    const currency = monitor.fair_value_currency ?? monitor.currency ?? priceCurrency ?? null;
    const comparableMargin = rowSafetyMargin(price ?? null, priceCurrency ?? null, value, currency);
    // Sin precio comparable en la fila manda el ratio del backend (ya
    // resolvió divisa/unidad): antes un 8-12x o 0,12x sin precio local se
    // leía «publicable» con aviso, y el potencial derivado lucía igual.
    const backendRatio = typeof monitor.fair_value_ratio === 'number'
        && Number.isFinite(monitor.fair_value_ratio) && monitor.fair_value_ratio > 0
        ? monitor.fair_value_ratio : null;
    const ratio = rowRatio(price ?? null, priceCurrency ?? null, value, currency) ?? backendRatio;
    const extreme = fairValueBand(ratio) === 'extreme';
    // Cuarentena general: extremo + no publicable no se enseña como número
    // (ni el ratio preciso, que se lee como señal), en fila, tarjeta,
    // cabecera y comparador. El motivo sustituye a la cifra; el backend
    // aplica la misma regla en la lectura canónica.
    if (isExtremeNonPublishable(monitor.fair_value_publishable, ratio)) {
        return {
            kind: 'none', value: null, currency, margin: null, ratio: null,
            sanity: 'extreme', extreme: true, quarantined: true,
            stale: monitor.fair_value_stale === true,
            source: monitor.fair_value_source, label,
            asOf: monitor.fair_value_as_of ?? null,
            reason: translateMessage(locale, 'researchShared.valuationSummary.backendReasons.quarantined'),
        };
    }
    // No publicable y sin ratio comparable (ni precio local en la misma
    // divisa/unidad ni ratio del backend): no se puede demostrar que la
    // cifra esté dentro de la banda 0,2x-5x, así que se retiene con su
    // motivo en vez de pintarla como orientativa. Es la misma puerta que
    // el comparador ya aplicaba por su cuenta y que Explorar/Inicio
    // aplican con el aviso de banda del backend; aquí la fila la saltaba
    // cuando el precio llegaba en otra divisa o no llegaba, y un extremo
    // (0,1x / 12,7x frente al precio de la fila) se leía como cifra.
    // La publicable revisada sí se enseña sin ratio: sin margen, con su
    // procedencia y fecha.
    if (!monitor.fair_value_publishable && ratio === null) {
        return {
            kind: 'none', value: null, currency, margin: null, ratio: null,
            sanity: 'unknown', extreme: false, quarantined: true,
            stale: monitor.fair_value_stale === true,
            source: monitor.fair_value_source, label,
            asOf: monitor.fair_value_as_of ?? null,
            reason: translateMessage(locale, 'researchShared.valuationSummary.fairValueReasons.needsPrice'),
        };
    }
    return {
        // Extremo = orientativo siempre, aunque la fuente lo declare
        // publicable: se enseña la cifra con aviso, sin margen ni potencial.
        kind: monitor.fair_value_publishable && !extreme ? 'publishable' : 'indicative',
        value,
        currency,
        // No publicable = sin margen decisorio (misma regla que
        // safetyMargin en Investigación); la cifra orientativa se queda
        // etiquetada, el porcentaje derivado no.
        margin: monitor.fair_value_publishable && !extreme && monitor.fair_value_stale !== true ? comparableMargin : null,
        ratio,
        sanity: fairValueBand(ratio),
        extreme,
        quarantined: false,
        stale: monitor.fair_value_stale === true,
        source: monitor.fair_value_source,
        label,
        asOf: monitor.fair_value_as_of ?? null,
        // Motivo visible de la cifra no publicable: el del backend si lo
        // trae; si no, se declara que aún no es publicable en vez de dejar
        // el «orientativo» sin porqué (antes el motivo solo vivía en el
        // title de la celda). La publicable degradada a orientativa por
        // extrema no lleva este motivo: su aviso es la banda.
        reason: humanFairValueReason(monitor.fair_value_reason, locale)
            ?? (monitor.fair_value_publishable
                ? null
                : translateMessage(locale, 'researchShared.valuationSummary.fairValueReasons.notPublishable')),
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
    /** Fuera de la banda 0,2x-5x: subconjunto de valuedNoSide/indicative, más los extremos no publicables en cuarentena (en unrated). */
    extreme: number;
    /** Segmento separado: cifra caducada, sin juicio sobre/infra. */
    stale: number;
    /** Sin valor justo: se declara, no se reparte. */
    unrated: number;
    /** Con cifra de valor justo en la fila (publicable u orientativa):
        numerador de la cobertura que la página declara una sola vez. */
    covered: number;
    /** Procedencia de TODOS los cubiertos (covered): tesis frente a motor.
        Antes solo contaba sobre/infravalorados y la nota de procedencia no
        cuadraba con la cobertura declarada encima. */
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
 * Conteos sobre/infravalorados SOLO con valor justo publicable, vigente,
 * dentro de la banda 0,2x-5x y lado declarado por el backend. El orientativo (cifra real del motor, no
 * publicable) va en su propio segmento inferido: ni se mezcla con el
 * publicable ni se declara «sin valoración» teniendo cifra en la fila.
 */
export function valuationBreakdown(monitors: readonly ValuationMonitorLike[], locale: Locale = 'es'): ValuationBreakdown {
    const breakdown: ValuationBreakdown = {
        total: monitors.length,
        overvalued: 0,
        undervalued: 0,
        indicative: 0,
        valuedNoSide: 0,
        extreme: 0,
        stale: 0,
        unrated: 0,
        covered: 0,
        byThesis: 0,
        byEngine: 0,
        labels: [],
        unratedReasons: [],
    };
    const reasonCounts = new Map<string | null, number>();
    for (const monitor of monitors) {
        // UNA clasificación para cabecera, fila y tarjeta. El ratio del
        // backend ya resolvió divisa/unidad (last_close crudo en peniques
        // daría un falso extremo x100 en Londres). Un extremo fuera de
        // 0,2x-5x o una cifra caducada
        // nunca cuentan como sobre/infravalorados aunque el backend traiga
        // un lado heredado: su fila los pinta como orientación sin margen.
        const reading = fairValueReading(monitor, null, null, locale);
        const extreme = reading.extreme;
        // El extremo en cuarentena cuenta como extremo y como sin
        // valoración (con su motivo), nunca como orientativo cubierto.
        if (extreme) breakdown.extreme += 1;
        if (reading.kind === 'none' || !monitor) {
            breakdown.unrated += 1;
            const reason = reading.reason?.trim() || humanFairValueReason(monitor?.fair_value_reason, locale) || null;
            reasonCounts.set(reason, (reasonCounts.get(reason) ?? 0) + 1);
            continue;
        }
        if (monitor.fair_value_source === 'tesis') breakdown.byThesis += 1;
        else breakdown.byEngine += 1;
        const label = reading.label?.trim();
        if (label && !breakdown.labels.includes(label)) breakdown.labels.push(label);
        const decisive = reading.kind === 'publishable' && !reading.stale && !extreme
            && (monitor.valuation_side === 'infravalorada' || monitor.valuation_side === 'sobrevalorada');
        if (reading.stale) breakdown.stale += 1;
        else if (decisive) {
            if (monitor.valuation_side === 'sobrevalorada') breakdown.overvalued += 1;
            else breakdown.undervalued += 1;
        } else if (reading.kind === 'indicative') breakdown.indicative += 1;
        else breakdown.valuedNoSide += 1;
    }
    breakdown.covered = breakdown.overvalued + breakdown.undervalued
        + breakdown.indicative + breakdown.valuedNoSide + breakdown.stale;
    breakdown.unratedReasons = [...reasonCounts.entries()]
        .map(([reason, count]) => ({ reason, count }))
        .sort((a, b) => b.count - a.count
            || Number(a.reason === null) - Number(b.reason === null)
            || (a.reason ?? '').localeCompare(b.reason ?? '', locale));
    return breakdown;
}

/**
 * Puesto relativo CANÓNICO de una fila: el único que la fila pinta y la
 * cabecera cuenta. Un `valuation_rank` suelto no basta: la misma lectura
 * visible que decide la cifra de la fila (fairValueReading sobre el monitor,
 * sin precio local que pueda divergir del ratio del backend) debe sostenerlo
 * — cifra publicable u orientativa, vigente y dentro de la banda 0,2x-5x.
 * Sin esto la cabecera contaba puestos de filas «sin valoración», en
 * cuarentena o caducadas y el numerador podía superar a las filas con cifra
 * (26/55 con puesto frente a 23 con cifra), cambiando entre refrescos sin
 * que cambiara ninguna fila.
 */
export function canonicalValueRank(monitor: ValuationMonitorLike, locale: Locale = 'es'): ValueRank | null {
    if (!monitor || !valueRankKey(monitor.valuation_rank)) return null;
    const reading = fairValueReading(monitor, null, null, locale);
    if (reading.kind === 'none' || reading.stale || reading.extreme) return null;
    return monitor.valuation_rank ?? null;
}

export type ValueRankCoverage = {
    /** Filas con puesto canónico (subconjunto de `covered`, siempre). */
    ranked: number;
    cheap: number;
    dear: number;
    peers: number;
    /** De los puestos, cuántos usan un valor orientativo. */
    indicative: number;
    /** Filas con cifra visible (publicable, orientativa o caducada). */
    covered: number;
    /** Con cifra pero sin puesto comparable: covered - ranked. */
    unranked: number;
};

/**
 * Recuento de la cabecera derivado de las MISMAS filas y la MISMA lectura
 * que pinta la tabla: ranked ≤ covered por construcción, y cheap/dear/peers
 * e indicative salen solo del conjunto con puesto canónico, nunca de ranks
 * que ninguna fila enseña.
 */
export function valueRankCoverage(monitors: readonly ValuationMonitorLike[], locale: Locale = 'es'): ValueRankCoverage {
    const rows = monitors.map((monitor) => ({
        kind: fairValueReading(monitor, null, null, locale).kind,
        rank: canonicalValueRank(monitor, locale),
    }));
    const covered = rows.filter((row) => row.kind !== 'none').length;
    const summary = valueRankSummary(rows.map((row) => row.rank));
    return {
        ...summary,
        indicative: rows.filter((row) => row.rank && row.kind === 'indicative').length,
        covered,
        unranked: covered - summary.ranked,
    };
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
