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

/** La campana numera lo mismo que la bandeja llama «por revisar»
 * (crítica+alta, actionableCount): con solo críticas el badge decía 14
 * mientras la bandeja decía «61 por revisar», y descartar o reconocer
 * una alta no bajaba la cifra, así que el botón parecía no funcionar.
 * El color sigue distinguiendo: rojo solo si hay críticas (HeaderAlertsLink).
 * Sin crítica ni alta no hay badge, aunque queden miles de media/baja/info. */
export function badgeLabel(count: OpenAlertsCount | null): string | null {
    if (!count) return null;
    const actionable = actionableCount(count);
    if (actionable <= 0) return null;
    return actionable > 999 ? '999+' : String(actionable);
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
