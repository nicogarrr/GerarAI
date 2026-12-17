/**
 * Salud de fuentes/proveedores (P11): lectura pura de GET /api/data-sources
 * (detalle autenticado). El registro del motor trae ~45 fuentes; pintarlas
 * todas sería ruido, así que la vista resume por estado y solo nombra las
 * que fallan, las degradadas, las frenadas por límite (429) y, plegadas,
 * las que aún no se han comprobado. Una fuente nunca sondeada es
 * «sin comprobar», nunca «sana».
 *
 * El titular se deriva de los conteos de esta misma lista, no del
 * `overall_status` del motor: ese agregado solo mira los carriles de
 * precios/fundamentales (para /estado) y puede decir «healthy» con
 * decenas de fuentes sin comprobar, lo que aquí se leía «Todo en
 * orden · … · 53 sin comprobar». Con problemas manda «degradado»; sin
 * problemas pero con sin comprobar, el titular lo dice; «Todo en
 * orden» solo cuando todas constan sanas.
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
    // Duplicadas por nombre se funden quedándose el PEOR estado: contarlas
    // dos veces inflaba el resumen y una copia sana tapaba la que falla
    // (y las claves React del panel colisionaban).
    const rank: Record<SourceHealthStatus, number> = { healthy: 0, unknown: 1, degraded: 2, failing: 3 };
    const byName = new Map<string, SourceHealth>();
    for (const item of root.sources) {
        const row = rec(item);
        if (!row || typeof row.name !== 'string' || row.name.trim() === '' || typeof row.status !== 'string' || !STATUSES.has(row.status)) continue;
        const next: SourceHealth = {
            name: row.name.trim(),
            status: row.status as SourceHealthStatus,
            lastCheckedAt: typeof row.last_checked_at === 'string' ? row.last_checked_at : null,
            consecutiveFailures:
                typeof row.consecutive_failures === 'number' && Number.isFinite(row.consecutive_failures)
                    ? Math.max(0, Math.trunc(row.consecutive_failures))
                    : 0,
        };
        const prev = byName.get(next.name);
        if (!prev) byName.set(next.name, next);
        else byName.set(next.name, {
            ...(rank[next.status] > rank[prev.status] ? next : prev),
            consecutiveFailures: Math.max(prev.consecutiveFailures, next.consecutiveFailures),
        });
    }
    const sources = [...byName.values()];
    if (sources.length === 0) return null;
    const counts: Record<SourceHealthStatus, number> = { healthy: 0, degraded: 0, failing: 0, unknown: 0 };
    for (const source of sources) counts[source.status] += 1;
    const brakeByProvider = new Map<string, number | null>();
    for (const item of Array.isArray(root.provider_brakes) ? root.provider_brakes : []) {
        const row = rec(item);
        if (!row || typeof row.provider !== 'string' || row.provider.trim() === '') continue;
        const ttl = typeof row.ttl_seconds === 'number' && Number.isFinite(row.ttl_seconds) ? row.ttl_seconds : null;
        // TTL agotado = freno ya levantado: decir «unos 1 min» era falso.
        if (ttl !== null && ttl <= 0) continue;
        const provider = row.provider.trim();
        const minutes = ttl === null ? null : Math.max(1, Math.ceil(ttl / 60));
        const prev = brakeByProvider.get(provider);
        brakeByProvider.set(provider, prev === undefined || prev === null ? minutes : minutes === null ? prev : Math.max(prev, minutes));
    }
    const brakes = [...brakeByProvider].map(([provider, minutesLeft]) => ({ provider, minutesLeft }));
    const overall = counts.failing + counts.degraded > 0
        ? 'degraded'
        : counts.unknown > 0
            ? 'unknown'
            : 'healthy';
    return {
        overall,
        checkedAt: typeof root.checked_at === 'string' ? root.checked_at : null,
        counts,
        problems: sources.filter((s) => s.status === 'failing' || s.status === 'degraded'),
        unchecked: sources.filter((s) => s.status === 'unknown'),
        brakes,
    };
}
