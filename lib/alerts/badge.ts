/**
 * Conteo de la campana de alertas: abiertas por severidad, tal como lo
 * devuelve GET /api/alerts/open-count (backend). Sin dato válido no hay
 * badge: un error de lectura nunca se pinta como «0» ni como un número
 * inventado.
 */
export type OpenAlertsCount = {
    open: number;
    critical: number;
    high: number;
    medium: number;
    low: number;
    info: number;
};

const SEVERITIES = ['critical', 'high', 'medium', 'low', 'info'] as const;

function nonNegativeInt(value: unknown): number | null {
    return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0
        ? value
        : null;
}

/** Valida la respuesta del backend; cualquier forma inesperada es null. */
export function parseOpenAlertsCount(value: unknown): OpenAlertsCount | null {
    if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
    const row = value as Record<string, unknown>;
    const open = nonNegativeInt(row.open);
    if (open === null) return null;
    const counts = {} as Record<(typeof SEVERITIES)[number], number>;
    for (const severity of SEVERITIES) {
        const count = nonNegativeInt(row[severity] ?? 0);
        if (count === null) return null;
        counts[severity] = count;
    }
    // El desglose debe cuadrar con el total; si no, no se afirma nada.
    const sum = SEVERITIES.reduce((total, severity) => total + counts[severity], 0);
    if (sum !== open) return null;
    return { open, ...counts };
}

/** Mismo filtro que la bandeja del servidor, antes de paginar. */
export function actionableCount(count: OpenAlertsCount): number {
    return count.critical + count.high;
}

/**
 * Definición canónica única del contador de alertas en TODAS las
 * superficies (Inicio, campana y bandeja «Por revisar»): eventos
 * abiertos de severidad efectiva crítica o alta, del mismo
 * OpenAlertsCount de GET /api/alerts/open-count. Ninguna superficie
 * numera con otra fuente (p. ej. el resumen de backlog, cuyo alcance
 * incluye reconocidas y puede divergir: Inicio decía «3 requieren
 * acción hoy» mientras la campana decía 74 por revisar, re-test
 * 2026-12-18 sobre 308a2adc).
 */
export function pendingReviewCount(count: OpenAlertsCount): number {
    return actionableCount(count);
}

/** La campana numera lo mismo que la bandeja llama «por revisar»
 * (crítica+alta, actionableCount): con solo críticas el badge decía 14
 * mientras la bandeja decía «61 por revisar», y descartar o reconocer
 * una alta no bajaba la cifra, así que el botón parecía no funcionar.
 * El color sigue distinguiendo: rojo solo si hay críticas (HeaderAlertsLink).
 * Sin crítica ni alta no hay badge, aunque queden miles de media/baja/info. */
export function badgeLabel(count: OpenAlertsCount | null): string | null {
    if (!count) return null;
    const actionable = pendingReviewCount(count);
    if (actionable <= 0) return null;
    return actionable > 999 ? '999+' : String(actionable);
}

/** Tras reconocer/descartar una abierta, el conteo local baja ya: la
 *  tarjeta sale de la bandeja al instante y el badge/pager no pueden
 *  seguir numerándola hasta que la relectura en segundo plano responda
 *  (si esa relectura falla o da 429, la cifra quedaba incoherente con
 *  lo visible y «descartar» parecía no funcionar). La relectura sigue
 *  siendo la autoridad y pisa este ajuste con el total del servidor.
 *  Severidad desconocida o cubeta a cero: no se inventa el descuento. */
export function decrementOpenCount(count: OpenAlertsCount, severity: string): OpenAlertsCount {
    if (!(SEVERITIES as readonly string[]).includes(severity)) return count;
    const key = severity as (typeof SEVERITIES)[number];
    if (count.open <= 0 || count[key] <= 0) return count;
    return { ...count, open: count.open - 1, [key]: count[key] - 1 };
}

/** Desglose de TODAS las abiertas, no solo las prioritarias de esta página. */
export function severitySummary(
    count: OpenAlertsCount,
    label: (severity: (typeof SEVERITIES)[number]) => string,
    format: (value: number) => string = String,
): string {
    return SEVERITIES
        .filter((severity) => count[severity] > 0)
        .map((severity) => `${label(severity)} ×${format(count[severity])}`)
        .join(' · ');
}
