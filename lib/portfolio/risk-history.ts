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

/**
 * Puerta del tearsheet (Sharpe y caída máxima, auditoría 7, hallazgo 6):
 * hacen falta 30 observaciones de retorno Y 30 sesiones de instantáneas.
 * Antes la puerta solo miraba `n_observations` (retornos de la serie) y la
 * nota de la propia página habla de sesiones: si la serie cualificada
 * trae retornos suficientes pero el historial visible tiene menos de 30
 * sesiones, las figuras no se muestran. Ninguna de las dos cifras se
 * rellena con otra.
 */
export function hasEnoughRiskHistoryForTearsheet(
    nObservations: number | null | undefined,
    nSnapshots: number | null | undefined,
): boolean {
    return hasEnoughRiskHistory(verifiedRiskCount(nObservations)) && hasEnoughRiskHistory(verifiedRiskCount(nSnapshots));
}

/** Snapshot and return counts must be whole, non-negative numbers. */
export function verifiedRiskCount(value: unknown): number | null {
    return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0 ? value : null;
}

/**
 * Progreso hacia la puerta doble: manda el conteo menor (valoraciones o
 * observaciones de rentabilidad). Pintar solo las valoraciones decía
 * «30 de 30» con 2 observaciones, en contradicción con el texto.
 */
export function riskHistoryProgress(
    nObservations: number | null | undefined,
    nSnapshots: number | null | undefined,
): number | null {
    const observations = verifiedRiskCount(nObservations);
    const snapshots = verifiedRiskCount(nSnapshots);
    if (observations === null || snapshots === null) return null;
    return Math.min(observations, snapshots, MIN_SESSIONS_FOR_RISK_STATS);
}
