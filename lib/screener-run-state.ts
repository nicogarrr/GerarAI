/**
 * Estado de ejecución del filtro ad-hoc de /screeners a partir de la query
 * (auditorías 9/10/11, 11-dic-2026).
 *
 * El chip de métrica del catálogo (`screenerCatalogHref`) enlaza a
 * `?left=roic&operator=%3E%3D` con la intención documentada de «abrir el
 * formulario con la métrica ya elegida (sin ejecutar)», pero la página lo
 * trataba como intento incompleto y mostraba el aviso ámbar «El filtro no
 * se ejecutó: falta la métrica o el valor» con el formulario vacío:
 * métrica sola es PREFILL, no intento. Un formulario enviado con el valor
 * vacío (`right=` presente pero vacío) sigue siendo intento incompleto.
 *
 * Puro y sin I/O: se prueba sin mocks (scripts/screener-prefill-guard.test.ts).
 */
export type ScreenRunQuery = {
    left?: string;
    operator?: string;
    right?: string;
    ranking?: string;
    direction?: string;
    /** Universo: 'watchlist' = solo Seguimiento; ausente/otro = todo. */
    universo?: string;
};

const FILTER_KEYS = ['left', 'operator', 'right', 'ranking', 'direction', 'universo'] as const;
export type RawScreenRunQuery = Partial<Record<(typeof FILTER_KEYS)[number] | 'pagina', string | string[]>>;

/** Duplicate keys are ambiguous, even when their values look identical. */
export function normalizeScreenRunQuery(raw: RawScreenRunQuery) {
    const query: ScreenRunQuery & { pagina?: string } = {};
    const duplicateFilter = FILTER_KEYS.some((key) => Array.isArray(raw[key]));
    for (const key of [...FILTER_KEYS, 'pagina'] as const) {
        const value = raw[key];
        if (typeof value === 'string') query[key] = value.trim();
    }
    return { query, duplicateFilter };
}

export function screenFormKey(query: ScreenRunQuery): string {
    return JSON.stringify(FILTER_KEYS.map((key) => query[key] ?? ''));
}

export type ScreenRunState = {
    /** Hay parámetros de filtro y no es solo prefill: la página intenta correr. */
    attemptedRun: boolean;
    /** Intento sin métrica o sin valor: aviso ámbar, sin correr. */
    incompleteRun: boolean;
    /** Solo métrica (chip del catálogo): prefill del formulario, sin aviso ni corrida. */
    isPrefill: boolean;
};

export function deriveScreenRunState(query: ScreenRunQuery): ScreenRunState {
    const hasLeft = (query.left ?? '').trim() !== '';
    const hasRight = (query.right ?? '').trim() !== '';
    const hasAny = query.left !== undefined || query.right !== undefined || query.ranking !== undefined;
    // Prefill solo cuando `right` y `ranking` ni siquiera están en la URL:
    // `right=` vacío es un envío del formulario, no un chip del catálogo.
    const isPrefill = hasLeft && query.right === undefined && query.ranking === undefined && query.universo === undefined;
    const attemptedRun = hasAny && !isPrefill;
    const incompleteRun = attemptedRun && (!hasLeft || !hasRight);
    return { attemptedRun, incompleteRun, isPrefill };
}
