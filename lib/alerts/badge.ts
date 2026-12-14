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
    return typeof value === 'number' && Number.isInteger(value) && value >= 0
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

/**
 * Texto del badge: solo lo accionable (críticas + altas del triaje).
 * Contar todas las abiertas —miles de medium/low/info ya decaídas por
 * edad— dejaba un «99+» permanente que no discrimina nada (auditoría
 * 2026-12-14: 4.953 abiertas). Sin críticas ni altas no hay badge; el
 * desglose completo sigue en el título/lector de pantalla
 * (severitySummary) y en la lista de /alerts.
 */
export function badgeLabel(count: OpenAlertsCount | null): string | null {
    if (!count) return null;
    const actionable = count.critical + count.high;
    if (actionable <= 0) return null;
    return actionable > 99 ? '99+' : String(actionable);
}

/**
 * Resumen discriminado por severidad para lector de pantalla y título:
 * solo severidades presentes, en orden de importancia. El total nunca se
 * etiqueta como crítico si solo una parte lo es.
 */
export function severitySummary(
    count: OpenAlertsCount,
    label: (severity: (typeof SEVERITIES)[number]) => string,
): string {
    return SEVERITIES
        .filter((severity) => count[severity] > 0)
        .map((severity) => `${label(severity)} ×${count[severity]}`)
        .join(' · ');
}
