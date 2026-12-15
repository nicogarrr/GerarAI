/**
 * Indicadores históricos de Cartera (Factores) derivados de las métricas
 * reales del tearsheet, con encogimiento por historial corto.
 *
 * Antes, con menos de 30 sesiones verificadas, consistencia/retorno/
 * resiliencia salían null y la pestaña enseñaba 1 de 5 indicadores pese a
 * tener Sharpe, acumulado y caída máxima reales del historial disponible.
 * Ahora la banda se calcula igual y se encoge hacia 50 en proporción al
 * historial (n/30): con 2 sesiones apenas se mueve del neutro, con 30 es
 * la banda firme de siempre. El resultado va etiquetado `provisional`
 * hasta completar las 30 sesiones; sin métrica real sigue siendo null
 * (ausencia declarada, nunca un 0 ni un 50 inventado).
 */

export const FACTOR_FULL_HISTORY_SESSIONS = 30;

export type FactorScoreInputs = {
    sharpe: number | null;
    winRate: number | null;
    cumulative: number | null;
    maxDrawdown: number | null;
    /** Observaciones de rentabilidad verificadas. */
    observations: number | null;
    /** Valoraciones (sesiones) verificadas. */
    snapshots: number | null;
};

export type FactorScores = {
    quality: number | null;
    growth: number | null;
    value: number | null;
    /** true si alguna banda es provisional por historial < 30 sesiones. */
    provisional: boolean;
    /** Sesiones que mandan (mínimo de observaciones y valoraciones). */
    sessions: number | null;
};

const clamp100 = (v: number) => Math.max(0, Math.min(100, Math.round(v)));

function finite(value: number | null): value is number {
    return typeof value === 'number' && Number.isFinite(value);
}

export function deriveFactorScores(inputs: FactorScoreInputs): FactorScores {
    const counts = [inputs.observations, inputs.snapshots]
        .filter((n): n is number => typeof n === 'number' && Number.isSafeInteger(n) && n >= 0);
    const sessions = counts.length === 2 ? Math.min(counts[0], counts[1]) : null;
    // Sin conteo verificado no hay encogimiento que declarar: null.
    if (sessions === null || sessions < 2) {
        return { quality: null, growth: null, value: null, provisional: false, sessions };
    }
    const confidence = Math.min(1, sessions / FACTOR_FULL_HISTORY_SESSIONS);
    const shrink = (raw: number | null): number | null =>
        raw === null ? null : clamp100(50 + (clamp100(raw) - 50) * confidence);

    const qualityRaw = finite(inputs.sharpe)
        ? (() => {
            const base = clamp100(50 + inputs.sharpe * 25);
            return finite(inputs.winRate)
                ? clamp100(base * 0.7 + inputs.winRate * 100 * 0.3)
                : base;
        })()
        : null;
    const growthRaw = finite(inputs.cumulative) ? clamp100(50 + inputs.cumulative * 200) : null;
    const valueRaw = finite(inputs.maxDrawdown) ? clamp100(100 + inputs.maxDrawdown * 200) : null;

    const quality = shrink(qualityRaw);
    const growth = shrink(growthRaw);
    const value = shrink(valueRaw);
    return {
        quality,
        growth,
        value,
        provisional: confidence < 1 && (quality !== null || growth !== null || value !== null),
        sessions,
    };
}
