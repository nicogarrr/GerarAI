/**
 * Deduplicación de eventos macro y entradas 8-K al pintar el calendario.
 *
 * La misma publicación llega a veces por dos fuentes con el título
 * ligeramente distinto (acentos, mayúsculas, puntuación), una copia con
 * hora y otra sin ella, o con otra clase (`kind`): la clave exacta
 * anterior (kind|fecha|hora|título) dejaba pasar el duplicado visible.
 * Aquí la identidad es fecha + título normalizado, y dos copias solo se
 * fusionan si las horas coinciden o a una le falta: dos eventos con el
 * mismo título a horas distintas son dos eventos. Se queda la copia más
 * completa (con hora, detalle y enlace), en la posición de la primera.
 */

export type MacroEventLike = {
    kind: string;
    date: string;
    time_et: string | null;
    title: string;
    detail: string | null;
    source_url: string;
};

const normalizeTitle = (text: string): string => text
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, ' ')
    .trim();

/** Hora comparable: «8:30» y «08:30» son la misma; sin hora, null. */
function normalizeTime(value: string | null): string | null {
    if (!value) return null;
    const match = /^(\d{1,2}):(\d{2})/.exec(value.trim());
    return match ? `${match[1].padStart(2, '0')}:${match[2]}` : value.trim();
}

const completeness = (event: MacroEventLike): number =>
    (event.time_et ? 4 : 0) + (event.detail ? 2 : 0) + (event.source_url ? 1 : 0);

/** Una fila por evento visible, sin perder la copia con hora/detalle. */
export function dedupeMacroEvents<T extends MacroEventLike>(events: T[]): T[] {
    const kept: T[] = [];
    for (const event of events) {
        const title = normalizeTitle(event.title ?? '');
        const time = normalizeTime(event.time_et);
        // Sin título no hay identidad visible que compartir: dos eventos
        // sin título el mismo día no son el mismo evento.
        if (!title) {
            kept.push(event);
            continue;
        }
        const index = kept.findIndex((other) =>
            other.date === event.date
            && normalizeTitle(other.title ?? '') === title
            && (normalizeTime(other.time_et) === time
                || normalizeTime(other.time_et) === null
                || time === null));
        if (index === -1) {
            kept.push(event);
        } else if (completeness(event) > completeness(kept[index])) {
            // La copia completa ocupa el hueco de la primera: el orden de
            // la lista no salta por qué fuente llegó antes.
            kept[index] = {
                ...event,
                time_et: event.time_et ?? kept[index].time_et,
                detail: event.detail ?? kept[index].detail,
                source_url: event.source_url || kept[index].source_url,
            };
        } else {
            // Aunque no gane, rellena los huecos de la copia que se queda:
            // detalle, enlace u hora que solo trae el duplicado no se pierden.
            kept[index] = {
                ...kept[index],
                time_et: kept[index].time_et ?? event.time_et,
                detail: kept[index].detail ?? event.detail,
                source_url: kept[index].source_url || event.source_url,
            };
        }
    }
    return kept;
}

export type EightKEntryLike = {
    document_id: number;
    ticker: string;
    filed_at: string | null;
    source_url: string;
    items: { code: string }[];
};

/**
 * Una fila por 8-K visible: el mismo documento servido dos veces (mismo
 * id, o misma URL SEC con otro id de ingesta) no se pinta
 * dos veces. Se queda la primera copia.
 */
export function dedupeEightKEntries<T extends EightKEntryLike>(entries: T[]): T[] {
    const seen = new Set<string>();
    return entries.filter((entry) => {
        // Solo id y URL del documento: dos 8-K distintos del mismo ticker
        // el mismo día con los mismos items son dos filings, no un duplicado.
        const identities = [
            // Un id ausente o 0 no identifica: compartirlo colapsaría
            // filings distintos en una sola fila.
            entry.document_id > 0 ? `id:${entry.document_id}` : '',
            entry.source_url?.trim() ? `url:${entry.source_url.trim()}` : '',
        ].filter(Boolean);
        if (identities.some((identity) => seen.has(identity))) return false;
        identities.forEach((identity) => seen.add(identity));
        return true;
    });
}
