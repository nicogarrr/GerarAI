import { ALERTS_READ_TIMEOUT_MS, type AlertInbox } from '@/lib/alerts/inbox';

/** Mantener la página anterior ante un fallo. Nunca repetir la mutación. */
export async function fetchAlertInbox(
    offset: number, priorityOnly: boolean, signal?: AbortSignal, search = '',
): Promise<AlertInbox> {
    const controller = new AbortController();
    const timeout = signal ? null : setTimeout(() => controller.abort(), ALERTS_READ_TIMEOUT_MS);
    try {
        const needle = search.trim();
        const query = `offset=${offset}&priority_only=${priorityOnly}`
            + (needle ? `&q=${encodeURIComponent(needle)}` : '');
        const response = await fetch(`/api/alerts/inbox?${query}`, { cache: 'no-store', signal: signal ?? controller.signal });
        if (!response.ok) throw new Error(`alert inbox http ${response.status}`);
        const { data, error } = await response.json() as { data?: AlertInbox; error?: string | null };
        // El sobre de sección aplana el 429 del motor a una clave: sin
        // traducirlo, la bandeja lo trataba como fallo genérico, borraba
        // el badge y no programaba el reintento tras la ventana.
        if (error === 'ui.sectionError.rateLimit') throw new Error('alert inbox http 429');
        // Solo la primera vista puede recibir el fallback explícito de un
        // motor anterior (404 ya comprobado por el servidor).
        const legacy = data?.page === null && offset === 0 && priorityOnly && !search.trim();
        if (error || !data || (!data.page && !legacy) || !Array.isArray(data.recent)) {
            throw new Error('Missing alert inbox page');
        }
        return data;
    } finally {
        if (timeout !== null) clearTimeout(timeout);
    }
}
