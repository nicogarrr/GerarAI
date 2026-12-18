import type { TriggeredAlertDelivery } from '@/lib/actions/alerts.actions';
import { actionableCount, parseOpenAlertsCount, type OpenAlertsCount } from '@/lib/alerts/badge';

export const INBOX_PAGE_SIZE = 15;

/** Presupuesto servidor→motor de las lecturas de alertas (bandeja,
 *  campana, reglas y muestra): la proyección exacta en frío tria todas
 *  las abiertas y ya se midió en ~11 s; con carga puede acercarse a
 *  este tope sin estar caída. Lo consume RESEARCH_TIMEOUTS.ALERTS_MS
 *  (lib/research/client.ts) para que servidor y navegador no diverjan. */
export const ALERTS_ENGINE_TIMEOUT_MS = 30_000;

/** Plazo del navegador para esas mismas lecturas: debe SOBREVIVIR al
 *  presupuesto servidor→motor, con margen para auth y serialización.
 *  Con 15 s en el navegador frente a 30 s en servidor, toda respuesta
 *  válida entre 15 y 30 s se abortaba en cliente: la bandeja declaraba
 *  error («Calculando el total…» sin resolver), Reconocer/Descartar
 *  quedaban deshabilitados (triageBlocked sin página exacta) y la
 *  campana conservaba un conteo viejo incoherente con la lista, aunque
 *  el servidor acababa respondiendo bien y el reintento apilaba otra
 *  lectura sobre la proyección en curso. */
export const ALERTS_READ_TIMEOUT_MS = ALERTS_ENGINE_TIMEOUT_MS + 5_000;

/** Espera antes del único reintento automático tras un 429 en /alerts.
 *  La ventana del motor es de 60 s y los rechazos también cuentan en
 *  ella: reintentar antes alarga el bloqueo. 61 s deja salir la ventana
 *  sin que el usuario tenga que recargar (auditoría 2026-12-16: a los
 *  60 s el badge volvía coherente, pero solo tras recargar a mano). */
export const ALERTS_RATE_RETRY_MS = 61_000;

/** Sondeo mientras la bandeja se declara fechada (page.stale): el motor
 *  refresca la proyección en fondo y sin sondeo el «actualizando…»
 *  quedaba fijo hasta recargar a mano aunque el refresco hubiera
 *  terminado segundos después. 15 s deja terminar un refresco típico
 *  (~11 s medidos) sin martillear; el tope acota el sondeo a ~3 min y
 *  después manda la fecha declarada, sin bucle infinito. */
export const ALERTS_STALE_POLL_MS = 15_000;
export const ALERTS_STALE_POLL_MAX = 12;

/** ¿Sigue sondeando la bandeja fechada? Agotado el tope ya no hay
 *  refresco en curso que anunciar: la etiqueta pasa de «actualizando…»
 *  a la fecha declarada a secas (con reintento manual), en vez de
 *  prometer una actualización que nadie está haciendo. */
export function alertsStaleUpdating(attempt: number): boolean {
    return attempt < ALERTS_STALE_POLL_MAX;
}

/** Metadatos de la misma lectura que las filas. No estimarlos desde la página. */
export type AlertInboxMeta = {
    total: number;
    offset: number;
    limit: number;
    priorityOnly: boolean;
    openCount: OpenAlertsCount;
    /** Fecha de la proyección del motor; stale = copia fechada en refresco. */
    asOf: string | null;
    stale: boolean;
    /** Búsqueda por ticker que el servidor aplicó a toda la bandeja
     *  (null = sin filtrar). total/openCount siguen siendo globales;
     *  filteredTotal es el tamaño de la vista filtrada que se pagina. */
    query?: string | null;
    filteredTotal?: number | null;
};

export type AlertInbox = {
    recent: TriggeredAlertDelivery[];
    page: AlertInboxMeta | null;
};

export function inboxSize(page: AlertInboxMeta): number {
    if (page.filteredTotal != null) return page.filteredTotal;
    return page.priorityOnly ? actionableCount(page.openCount) : page.total;
}

export function parseInboxPage(value: unknown, length: number): AlertInboxMeta | null {
    if (!value || typeof value !== 'object') return null;
    const { total, offset, limit, priority_only: priorityOnly, open_count, as_of: asOf, stale, query, filtered_total: filteredTotal } = value as Record<string, unknown>;
    const openCount = parseOpenAlertsCount(open_count);
    if (!openCount || typeof priorityOnly !== 'boolean'
        || typeof total !== 'number' || !Number.isSafeInteger(total) || total < openCount.open
        || typeof offset !== 'number' || !Number.isSafeInteger(offset) || offset < 0
        || typeof limit !== 'number' || !Number.isSafeInteger(limit) || limit < 1 || limit > 100) return null;
    // Motor anterior sin fechar: asOf null y stale false, sin inventar fecha.
    if ((asOf !== undefined && asOf !== null && (typeof asOf !== 'string' || Number.isNaN(Date.parse(asOf))))
        || (stale !== undefined && typeof stale !== 'boolean')) return null;
    // Motor anterior sin búsqueda en servidor: query/filteredTotal
    // ausentes = sin filtrar. Si vienen, deben cuadrar entre sí: una
    // búsqueda sin su total filtrado paginaría contra el global.
    if ((query !== undefined && query !== null && (typeof query !== 'string' || !query.trim() || query.length > 20))
        || (filteredTotal !== undefined && filteredTotal !== null
            && (typeof filteredTotal !== 'number' || !Number.isSafeInteger(filteredTotal) || filteredTotal < 0))
        || (typeof query === 'string') !== (typeof filteredTotal === 'number')) return null;
    const page = {
        total, offset, limit, priorityOnly, openCount,
        asOf: typeof asOf === 'string' ? asOf : null, stale: stale === true,
        query: typeof query === 'string' ? query : null,
        filteredTotal: typeof filteredTotal === 'number' ? filteredTotal : null,
    };
    const size = inboxSize(page);
    if (offset > Math.max(0, size - 1) || length !== Math.min(limit, size - offset)) return null;
    return page;
}

export const ALERT_INBOX_COUNT = 'gerarai:alert-inbox-count';
export const ALERT_INBOX_REFRESH = 'gerarai:alert-inbox-refresh';
/** Mutación de reglas desde un panel hermano; sin símbolos ni datos de cuenta. */
export const ALERT_RULES_REFRESH = 'gerarai:alert-rules-refresh';

/** Solo se comparte el desglose de esta pestaña; ni filas ni datos persistidos. */
export function publishInboxCount(count: OpenAlertsCount | null) {
    window.dispatchEvent(new CustomEvent(ALERT_INBOX_COUNT, { detail: count }));
}
