/**
 * Presentación del calendario de catalizadores: orden, duplicados y resumen.
 *
 * Auditoría 2026-12-15: los grupos salían en orden de llegada del backend
 * (el día 12 antes que el 10), el mismo evento servido dos veces se
 * pintaba dos veces y la cabecera anunciaba `count` aunque la lista
 * enseñara otro número. Aquí vive la única regla: deduplicar el mismo
 * hecho, ordenar por fecha ascendente (lo próximo primero) y resumir
 * qué viene y si algo requiere revisar, sobre el mismo universo que se
 * pinta.
 */

export type CatalystEventLike = {
    date: string;
    ticker: string;
    type: string;
    title: string;
    detail: string | null;
    origin?: 'cartera' | 'watchlist';
};

/** Tipos que piden revisar algo; el resto es informativo (cobro/resultados). */
const ACTION_TYPES = new Set(['corporate_action', 'filing_deadline']);

const dayOf = (value: string): string => String(value ?? '').slice(0, 10);

/** Identidad visible del hecho: empresa, tipo, día y título normalizado. */
function eventKey(event: CatalystEventLike): string {
    const title = String(event.title ?? '')
        .normalize('NFD')
        .replace(/[\u0300-\u036f]/g, '')
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, ' ')
        .trim();
    return `${String(event.ticker ?? '').trim().toUpperCase()}|${event.type}|${dayOf(event.date)}|${title}`;
}

/**
 * Una fila por hecho y orden cronológico ascendente. Entre duplicados
 * manda la copia de cartera sobre la de watchlist y la que trae detalle:
 * es la que más verdad aporta sin inventar nada.
 */
export function dedupeSortCatalystEvents<T extends CatalystEventLike>(events: readonly T[]): T[] {
    const byKey = new Map<string, T>();
    for (const event of events) {
        const key = eventKey(event);
        const current = byKey.get(key);
        if (!current) {
            byKey.set(key, event);
            continue;
        }
        const rank = (row: T) => (row.origin === 'cartera' ? 2 : 0) + (row.detail ? 1 : 0);
        if (rank(event) > rank(current)) byKey.set(key, event);
    }
    return [...byKey.values()].sort((a, b) =>
        dayOf(a.date).localeCompare(dayOf(b.date))
        || String(a.ticker).localeCompare(String(b.ticker))
        || String(a.type).localeCompare(String(b.type)));
}

type CalendarWithEvents = { events: readonly CatalystEventLike[] };
const prepared = new WeakMap<Promise<CalendarWithEvents>, Promise<readonly CatalystEventLike[]>>();

/** Cabecera y lista comparten la preparación solo dentro de la misma lectura. */
export function prepareCatalystCalendarEvents<T extends CatalystEventLike>(
    calendarPromise: Promise<{ events: readonly T[] }>,
): Promise<readonly T[]> {
    const cached = prepared.get(calendarPromise);
    if (cached) return cached as Promise<readonly T[]>;
    const events = calendarPromise.then(({ events }) =>
        dedupeSortCatalystEvents(Array.isArray(events) ? events : []));
    prepared.set(calendarPromise, events);
    return events;
}

export type CatalystSummary<T extends CatalystEventLike> = {
    total: number;
    /** En los próximos 7 días desde `desde` (inclusive). */
    next7: number;
    fromPortfolio: number;
    fromWatchlist: number;
    /** Acción corporativa o plazo: lo que conviene revisar. */
    needsReview: number;
    next: T | null;
};

export function summarizeCatalystEvents<T extends CatalystEventLike>(
    events: readonly T[],
    desde: string,
): CatalystSummary<T> {
    const start = dayOf(desde);
    const limit = new Date(`${start}T00:00:00Z`);
    limit.setUTCDate(limit.getUTCDate() + 6);
    const limitDay = Number.isNaN(limit.getTime()) ? start : limit.toISOString().slice(0, 10);
    return {
        total: events.length,
        next7: events.filter((event) => dayOf(event.date) >= start && dayOf(event.date) <= limitDay).length,
        fromPortfolio: events.filter((event) => event.origin !== 'watchlist').length,
        fromWatchlist: events.filter((event) => event.origin === 'watchlist').length,
        needsReview: events.filter((event) => ACTION_TYPES.has(event.type)).length,
        next: events[0] ?? null,
    };
}
