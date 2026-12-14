import type { AlertInbox } from '@/lib/alerts/inbox';

/** Mantener la página anterior ante un fallo. Nunca repetir la mutación. */
export async function fetchAlertInbox(offset: number, priorityOnly: boolean): Promise<AlertInbox> {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 15_000);
    try {
        const query = `offset=${offset}&priority_only=${priorityOnly}`;
        const response = await fetch(`/api/alerts/inbox?${query}`, { cache: 'no-store', signal: controller.signal });
        if (!response.ok) throw new Error(`alert inbox http ${response.status}`);
        const { data, error } = await response.json() as { data?: AlertInbox; error?: string | null };
        if (error || !data?.page || !Array.isArray(data.recent)) throw new Error('Missing alert inbox page');
        return data;
    } finally {
        clearTimeout(timeout);
    }
}
