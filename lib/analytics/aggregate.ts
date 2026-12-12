/**
 * Analítica agregada RGPD (1.000 MAU): contadores diarios sin PII.
 *
 * Diseño deliberadamente pobre en datos:
 * - Solo dos eventos de una lista blanca y un «bucket» de ruta grueso
 *   (`/research/[ticker]`, nunca el ticker, nunca la query, nunca un id).
 * - Sin userId, sin IP, sin user-agent, sin cookie de seguimiento: el
 *   contador diario es el único registro y no puede reidentificar a nadie.
 * - Retención 90 días por TTL de Mongo sobre `expiresAt`.
 * - Al leer, los buckets con menos de K_ANONYMITY eventos se suprimen:
 *   con pocos usuarios, «3 visitas a /taxes» ya es información personal
 *   de facto.
 * - Apagada por defecto (`ANALYTICS_AGGREGATE_ENABLED=true` la enciende en
 *   servidor; el beacon del cliente exige además el flag público de build).
 *   Opt-out del usuario y señales DNT/GPC se respetan en el cliente
 *   (components/analytics/AnalyticsBeacon.tsx).
 *
 * Módulo puro: lo prueban los guards sin levantar Next ni Mongo.
 */

export const ANALYTICS_EVENTS = ['page_view', 'feature_used'] as const;
export type AnalyticsEvent = (typeof ANALYTICS_EVENTS)[number];

export const ANALYTICS_RETENTION_DAYS = 90;
export const ANALYTICS_K_ANONYMITY = 5;
export const ANALYTICS_OPT_OUT_KEY = 'gerarai:analytics-opt-out';

/** Primer segmento de ruta conocido; el resto cae en `other`. */
const ROUTE_BUCKETS = new Set([
    'inicio', 'research', 'portfolio', 'watchlist', 'screener', 'propicks',
    'alerts', 'calendar', 'taxes', 'risk', 'knowledge', 'discover', 'mercados',
    'settings', 'security', 'help', 'precios', 'metodologia', 'privacidad',
    'terminos', 'estado', 'export', 'dca', 'insider', 'ownership',
    'paper-trading', 'recomendaciones', 'inversores', 'plan', 'search',
]);

/**
 * Reduce una ruta a su bucket grueso. `/research/AAPL?x=1` → `research`;
 * `/` → `landing`; cualquier cosa rara → `other`. Nunca devuelve el
 * segundo segmento (ticker, id, token).
 */
export function routeBucket(pathname: unknown): string {
    if (typeof pathname !== 'string') return 'other';
    const clean = pathname.split(/[?#]/)[0] ?? '';
    if (clean === '/' || clean === '') return 'landing';
    const first = clean.split('/').filter(Boolean)[0] ?? '';
    return ROUTE_BUCKETS.has(first) ? first : 'other';
}

export type AnalyticsHit = { event: AnalyticsEvent; bucket: string };

/**
 * Valida el cuerpo del beacon. Solo acepta {event, path} de la lista
 * blanca; cualquier campo extra (userId, email, props…) invalida el hit:
 * el cliente legítimo nunca los manda y un cliente que los manda está
 * intentando colar PII en un almacén que promete no tenerla.
 */
export function parseAnalyticsHit(body: unknown): AnalyticsHit | null {
    if (!body || typeof body !== 'object' || Array.isArray(body)) return null;
    const keys = Object.keys(body as Record<string, unknown>);
    if (keys.some((k) => k !== 'event' && k !== 'path')) return null;
    const { event, path } = body as { event?: unknown; path?: unknown };
    if (!(ANALYTICS_EVENTS as readonly unknown[]).includes(event)) return null;
    if (typeof path !== 'string' || path.length > 200 || !path.startsWith('/')) return null;
    return { event: event as AnalyticsEvent, bucket: routeBucket(path) };
}

/** Día UTC `YYYY-MM-DD`: la granularidad más fina que se guarda. */
export function analyticsDay(now: Date): string {
    return now.toISOString().slice(0, 10);
}

export function analyticsExpiresAt(now: Date): Date {
    return new Date(now.getTime() + ANALYTICS_RETENTION_DAYS * 24 * 60 * 60 * 1000);
}

export function analyticsEnabled(env: Record<string, string | undefined>): boolean {
    return env.ANALYTICS_AGGREGATE_ENABLED === 'true';
}

/** Suprime buckets pequeños al leer (k-anonimato). */
export function suppressSmallBuckets<T extends { count: number }>(rows: T[]): T[] {
    return rows.filter((r) => r.count >= ANALYTICS_K_ANONYMITY);
}
