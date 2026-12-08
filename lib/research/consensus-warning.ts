/**
 * Aviso de consenso de la ficha de tesis (puro, sin i18n).
 *
 * El motor guarda en `valuation_basis.consensus_check.warning` el aviso que se
 * emite cuando el valor propio cae fuera del rango de objetivos de los analistas
 * y la conciliación deja sin explicar más del 75 % de la diferencia. Es un aviso:
 * no bloquea la publicación ni cambia la cifra. Aquí solo se lee con validación
 * estricta: una cifra ausente o no finita no se inventa, el aviso se omite.
 */
export const CONSENSUS_WARNING_CODE = 'consenso_fuera_de_rango_sin_conciliar';

export type ConsensusWarning = {
    ourValue: number;
    consensus: number;
    /** Diferencia relativa con signo: (nuestro − consenso) / consenso. */
    gap: number;
    targetLow: number | null;
    targetHigh: number | null;
    /** El valor propio queda por encima del consenso. */
    above: boolean;
};

function finite(value: unknown): number | null {
    if (value === null || value === undefined || value === '' || typeof value === 'boolean') return null;
    const parsed = typeof value === 'number' ? value : Number(value);
    return Number.isFinite(parsed) ? parsed : null;
}

export function extractConsensusWarning(valuationBasis: unknown): ConsensusWarning | null {
    if (!valuationBasis || typeof valuationBasis !== 'object') return null;
    const check = (valuationBasis as Record<string, unknown>).consensus_check;
    if (!check || typeof check !== 'object') return null;
    const warning = (check as Record<string, unknown>).warning;
    if (!warning || typeof warning !== 'object') return null;
    const w = warning as Record<string, unknown>;
    if (w.code !== CONSENSUS_WARNING_CODE) return null;
    const ourValue = finite(w.our_value);
    const consensus = finite(w.consensus);
    const gap = finite(w.gap_pct);
    if (ourValue === null || consensus === null || gap === null || consensus <= 0) return null;
    const low = finite(w.target_low);
    const high = finite(w.target_high);
    const range = low !== null && high !== null && low <= high;
    return {
        ourValue,
        consensus,
        gap,
        targetLow: range ? low : null,
        targetHigh: range ? high : null,
        above: gap > 0,
    };
}

/**
 * Unidad en la que el motor guardó `our_value` y `consensus` (el consenso ya va
 * escalado a la unidad del valor). Es `valuation_basis.value_currency`; solo si
 * falta se usa la divisa de la ficha. Con una ficha en GBp y un valor en GBP,
 * pintar la divisa de la ficha mostraría 2,39 como "2,39 p".
 */
export function consensusWarningCurrency(valuationBasis: unknown, fallback: string): string {
    if (valuationBasis && typeof valuationBasis === 'object') {
        const unit = (valuationBasis as Record<string, unknown>).value_currency;
        if (typeof unit === 'string' && unit.trim()) return unit.trim();
    }
    return fallback;
}
