/**
 * Salud de fuentes/proveedores (P11): lectura pura de GET /api/data-sources
 * (detalle autenticado). El registro del motor trae ~45 fuentes; pintarlas
 * todas sería ruido, así que la vista resume por estado y solo nombra las
 * que fallan, las degradadas, las frenadas por límite (429) y, plegadas,
 * las que aún no se han comprobado. Una fuente nunca sondeada es
 * «sin comprobar», nunca «sana».
 */
export type SourceHealthStatus = 'healthy' | 'degraded' | 'failing' | 'unknown';

export type SourceHealth = {
    name: string;
    status: SourceHealthStatus;
    lastCheckedAt: string | null;
    consecutiveFailures: number;
};

export type DataSourcesHealth = {
    overall: 'healthy' | 'degraded' | 'unknown';
    checkedAt: string | null;
    counts: Record<SourceHealthStatus, number>;
    problems: SourceHealth[];
    unchecked: SourceHealth[];
    /** Proveedores con freno por límite abierto (429), con minutos restantes. */
    brakes: { provider: string; minutesLeft: number | null }[];
};

const STATUSES: ReadonlySet<string> = new Set(['healthy', 'degraded', 'failing', 'unknown']);

function rec(value: unknown): Record<string, unknown> | null {
    return value && typeof value === 'object' && !Array.isArray(value)
        ? (value as Record<string, unknown>)
        : null;
}

export function parseDataSourcesHealth(payload: unknown): DataSourcesHealth | null {
    const root = rec(payload);
    if (!root || !Array.isArray(root.sources)) return null;
    const sources: SourceHealth[] = [];
    for (const item of root.sources) {
        const row = rec(item);
        if (!row || typeof row.name !== 'string' || typeof row.status !== 'string' || !STATUSES.has(row.status)) continue;
        sources.push({
            name: row.name,
            status: row.status as SourceHealthStatus,
            lastCheckedAt: typeof row.last_checked_at === 'string' ? row.last_checked_at : null,
            consecutiveFailures:
                typeof row.consecutive_failures === 'number' && Number.isFinite(row.consecutive_failures)
                    ? row.consecutive_failures
                    : 0,
        });
    }
    if (sources.length === 0) return null;
    const counts: Record<SourceHealthStatus, number> = { healthy: 0, degraded: 0, failing: 0, unknown: 0 };
    for (const source of sources) counts[source.status] += 1;
    const brakes = (Array.isArray(root.provider_brakes) ? root.provider_brakes : []).flatMap((item) => {
        const row = rec(item);
        if (!row || typeof row.provider !== 'string') return [];
        const ttl = typeof row.ttl_seconds === 'number' && Number.isFinite(row.ttl_seconds) ? row.ttl_seconds : null;
        return [{ provider: row.provider, minutesLeft: ttl === null ? null : Math.max(1, Math.ceil(ttl / 60)) }];
    });
    const overall = root.overall_status === 'healthy' || root.overall_status === 'degraded'
        ? root.overall_status
        : 'unknown';
    return {
        overall,
        checkedAt: typeof root.checked_at === 'string' ? root.checked_at : null,
        counts,
        problems: sources.filter((s) => s.status === 'failing' || s.status === 'degraded'),
        unchecked: sources.filter((s) => s.status === 'unknown'),
        brakes,
    };
}
