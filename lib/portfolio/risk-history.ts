/**
 * Sharpe y caída máxima con 2 sesiones de historial son números sin sentido
 * estadístico (p. ej. Sharpe -5,55 con 2 sesiones). Hasta tener esta cantidad
 * de sesiones no se pintan: la tarjeta dice «historial insuficiente» y cuántas
 * sesiones hay. Nunca se rellena con otra cifra.
 */
export const MIN_SESSIONS_FOR_RISK_STATS = 30;

export function hasEnoughRiskHistory(sessions: number | null | undefined): boolean {
    return typeof sessions === 'number' && Number.isFinite(sessions) && sessions >= MIN_SESSIONS_FOR_RISK_STATS;
}
