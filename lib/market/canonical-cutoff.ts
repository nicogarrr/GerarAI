/**
 * Fecha de corte canónica ÚNICA para las superficies de precios.
 *
 * El problema (retest 2026-12-18, 4,7): cada superficie declaraba su
 * propia fecha — Explorar la sesión común (moda) de su tabla, la
 * watchlist solo la fecha por fila, Inicio otra por fila y Mercados
 * un rango — así que el mismo cierre parecía de días distintos según
 * la pantalla y una tabla mezclada se leía como foto única.
 *
 * Regla: hay UNA fecha de corte, la última sesión cuyo cierre ya
 * debería existir (`expectedLatestCloseDate`, la misma que juzga la
 * frescura del screener), y se declara igual en todas las superficies
 * junto a cuántos precios están en ese corte o posteriores, cuántos
 * son de sesiones anteriores (con su rango) y cuántos no declaran
 * sesión. La fila que difiere del corte sigue declarando la suya;
 * ninguna superficie inventa su propio corte (ni la moda, ni la fecha
 * más reciente, ni la hora de carga).
 *
 * Módulo puro: sin red ni formato; la UI formatea con su locale.
 */

// @ts-expect-error TS5097: los guards de Node importan este módulo con strip-types.
import { expectedLatestCloseDate, sessionDateEt } from './quote-freshness.ts';

export type CanonicalCutoff = {
    /** La única fecha de corte declarada (YYYY-MM-DD). */
    cutoff: string;
    total: number;
    /** Precios con sesión válida declarada. */
    dated: number;
    /** Sin sesión válida: ausente, imposible o futura más allá del margen de huso. */
    undated: number;
    /** En el corte o posteriores (cierre vigente o sesión en curso). */
    atOrAfterCutoff: number;
    /** De sesiones anteriores al corte: la mezcla que hay que declarar. */
    older: number;
    /** Rango real de las sesiones anteriores, si las hay. */
    oldestOlder: string | null;
    latestOlder: string | null;
    /** Sesión más antigua y más reciente declaradas, si las hay. */
    oldest: string | null;
    latest: string | null;
    /** Todos fechados y ninguno anterior al corte. */
    complete: boolean;
};

const DATE_PREFIX_RE = /^(\d{4}-\d{2}-\d{2})(?:[T ].*)?$/;

/**
 * Normaliza una fecha de sesión declarada: acepta `YYYY-MM-DD` y el
 * prefijo de fecha de un ISO con hora (la sesión es el día literal que
 * declara la fuente, no el día UTC del instante). Una fecha imposible
 * («2026-02-30») o con otro formato no es una sesión: null.
 */
export function normalizeSessionDate(value: string | null | undefined): string | null {
    if (typeof value !== 'string') return null;
    const match = DATE_PREFIX_RE.exec(value.trim());
    if (!match) return null;
    const day = match[1];
    const parsed = new Date(`${day}T12:00:00Z`);
    return Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0, 10) === day ? day : null;
}

/** Sesión de un precio: la declarada o, si solo hay timestamp, su día ET. */
export function priceSessionDate(price: {
    priceAsOf?: string | null;
    priceTimestamp?: number | null;
}): string | null {
    const declared = normalizeSessionDate(price.priceAsOf);
    if (declared) return declared;
    const stamp = price.priceTimestamp;
    return typeof stamp === 'number' && Number.isFinite(stamp) && stamp > 0
        ? sessionDateEt(stamp)
        : null;
}

/**
 * Resume las sesiones de un conjunto contra el corte canónico.
 *
 * Una sesión posterior al corte es legítima (sesión en curso, o una
 * plaza que ya cerró «mañana» respecto a Nueva York, p. ej. Sídney):
 * cuenta como vigente, no como mezcla. Solo es dato roto —y cuenta
 * como sin fecha— una sesión más de un día por delante de hoy en
 * Nueva York, el mismo margen que aplica `selectDatedClose`.
 */
export function canonicalCutoff(
    values: readonly (string | null | undefined)[],
    nowMs: number = Date.now(),
): CanonicalCutoff {
    const cutoff = expectedLatestCloseDate(nowMs);
    const maxSession = new Date(nowMs + 86_400_000).toISOString().slice(0, 10);
    const dates: string[] = [];
    for (const value of values) {
        const day = normalizeSessionDate(value);
        if (day && day <= maxSession) dates.push(day);
    }
    dates.sort();
    const olderDates = dates.filter((day) => day < cutoff);
    return {
        cutoff,
        total: values.length,
        dated: dates.length,
        undated: values.length - dates.length,
        atOrAfterCutoff: dates.length - olderDates.length,
        older: olderDates.length,
        oldestOlder: olderDates[0] ?? null,
        latestOlder: olderDates[olderDates.length - 1] ?? null,
        oldest: dates[0] ?? null,
        latest: dates[dates.length - 1] ?? null,
        complete: values.length > 0 && dates.length === values.length && olderDates.length === 0,
    };
}
