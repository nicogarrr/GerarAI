import type { ExperienceMode } from '@/lib/ui/experience-mode';

/**
 * Lectura común de Mercados / Hoy / Resúmenes / Macro / Cripto.
 *
 * Tres reglas que las pantallas compartían a medias y por eso se veían
 * fechas mezcladas y cifras que no reconciliaban:
 *
 * 1. As-of único o declarado mixto: si todas las fechas coinciden se
 *    declara una vez; si difieren se declara el rango y cada fila
 *    conserva la suya. Nunca se presenta como foto única un conjunto
 *    de sesiones distintas.
 * 2. Conversión FX explícita: un tipo EUR/USD se lee en las dos
 *    direcciones con el mismo tipo (100 € -> $ y 100 $ -> €), para
 *    que la referencia diaria del BCE y el intradía de Divisas no
 *    parezcan dos cifras contradictorias sin explicación.
 * 3. Conteos que suman: con dato + sin dato = total, siempre a la
 *    vista junto a la fuente. Un conteo que no reconcilia es un
 *    defecto de lectura, no un detalle de copy.
 */

export type AsOfSummary =
    | { kind: 'none'; dates: [] }
    | { kind: 'single'; dates: [string]; date: string }
    | { kind: 'mixed'; dates: string[]; earliest: string; latest: string };

/** Resume las fechas (ISO, ordenables como texto) de un conjunto. */
export function summarizeAsOf(values: readonly (string | null | undefined)[]): AsOfSummary {
    const dates = [...new Set(values.filter((v): v is string => Boolean(v && v.trim())))].sort();
    if (dates.length === 0) return { kind: 'none', dates: [] };
    if (dates.length === 1) return { kind: 'single', dates: [dates[0]], date: dates[0] };
    return { kind: 'mixed', dates, earliest: dates[0], latest: dates[dates.length - 1] };
}

export type FxConversionExample = {
    /** 100 unidades de la divisa base en divisa cotizada. */
    base100InQuote: number;
    /** 100 unidades de la divisa cotizada en divisa base. */
    quote100InBase: number;
};

/**
 * Ejemplo de conversión con un tipo cotizado como «cotizada por 1
 * base» (EUR/USD 1,1734 = 1,1734 USD por 1 EUR): 100 EUR son
 * 117,34 USD y 100 USD son 85,22 EUR. Sin tipo finito y positivo no
 * hay ejemplo: no se inventa la dirección del cruce.
 */
export function fxConversionExample(rate: number | null | undefined): FxConversionExample | null {
    if (rate === null || rate === undefined || !Number.isFinite(rate) || rate <= 0) return null;
    return { base100InQuote: 100 * rate, quote100InBase: 100 / rate };
}

export type CoverageCounts = { total: number; withData: number; withoutData: number };

/** Conteos que reconciliaban: withData + withoutData = total. */
export function coverageCounts<T>(items: readonly T[], hasData: (item: T) => boolean): CoverageCounts {
    const withData = items.filter(hasData).length;
    return { total: items.length, withData, withoutData: items.length - withData };
}

export type ResumenNivel = {
    /** Explicación en lenguaje llano antes de las cifras. */
    plain: boolean;
    /** Conteos completos (suben/bajan/sin cambio/medidos) a la vista. */
    counts: boolean;
    /** Extremos y VIX a la vista; si no, plegados tras un toque. */
    detailOpen: boolean;
    /** As-of completo: sesión, excluidos de otra sesión y hora. */
    fullAsOf: boolean;
};

/**
 * Densidad del resumen diario por nivel: mismo dato, distinta
 * presentación. Simple lee primero el qué significa y pliega el
 * detalle (sigue en la pantalla, a un toque); Intermedio ve el
 * resumen con conteos; Experto ve además el as-of completo sin
 * explicación básica repetida.
 */
export function resumenNivel(mode: ExperienceMode): ResumenNivel {
    if (mode === 'principiante') return { plain: true, counts: false, detailOpen: false, fullAsOf: false };
    if (mode === 'intermedio') return { plain: false, counts: true, detailOpen: true, fullAsOf: false };
    return { plain: false, counts: true, detailOpen: true, fullAsOf: true };
}
