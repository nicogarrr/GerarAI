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
    // Datos parciales: con un solo conteo verificado las bandas se calculan
    // con ese conteo y van etiquetadas provisionales (antes un conteo
    // ausente anulaba las tres bandas pese a tener métricas reales).
    // Sin ningún conteo no hay encogimiento que declarar: null.
    const sessions = counts.length > 0 ? Math.min(...counts) : null;
    const partialCount = counts.length === 1;
    if (sessions === null || sessions < 2) {
        return { quality: null, growth: null, value: null, provisional: false, sessions };
    }
    const confidence = Math.min(1, sessions / FACTOR_FULL_HISTORY_SESSIONS);
    const shrink = (raw: number | null): number | null =>
        raw === null ? null : clamp100(50 + (clamp100(raw) - 50) * confidence);

    // Rangos reales de cada métrica: un winRate en % (60 en vez de 0,6) o
    // una caída máxima con el signo cambiado (+0,05) no son la métrica que
    // dicen ser; antes el primero saturaba la banda a 100 y el segundo
    // premiaba con 100 la «resiliencia». Fuera de rango = métrica ausente
    // para ese componente, nunca un extremo inventado.
    const winRate = finite(inputs.winRate) && inputs.winRate >= 0 && inputs.winRate <= 1
        ? inputs.winRate : null;
    const maxDrawdown = finite(inputs.maxDrawdown) && inputs.maxDrawdown >= -1 && inputs.maxDrawdown <= 0
        ? inputs.maxDrawdown : null;
    const qualityRaw = finite(inputs.sharpe)
        ? (() => {
            const base = clamp100(50 + inputs.sharpe * 25);
            return winRate !== null
                ? clamp100(base * 0.7 + winRate * 100 * 0.3)
                : base;
        })()
        : null;
    // Acumulado < -100 % es imposible (no se pierde más de lo invertido en
    // una cartera sin apalancar el retorno): mismo criterio de rango que
    // winRate/drawdown, métrica ausente en vez de banda saturada a 0.
    const growthRaw = finite(inputs.cumulative) && inputs.cumulative >= -1
        ? clamp100(50 + inputs.cumulative * 200) : null;
    const valueRaw = maxDrawdown !== null ? clamp100(100 + maxDrawdown * 200) : null;

    const quality = shrink(qualityRaw);
    const growth = shrink(growthRaw);
    const value = shrink(valueRaw);
    return {
        quality,
        growth,
        value,
        provisional: (confidence < 1 || partialCount)
            && (quality !== null || growth !== null || value !== null),
        sessions,
    };
}
