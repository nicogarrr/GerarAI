import type { TelegramStatus } from '@/lib/actions/telegram.actions';
import type { AlertInboxMeta } from '@/lib/alerts/inbox';
import { fetchAlertInbox } from '@/lib/alerts/alerts-inbox-fetch';
import type { TriggeredAlertDelivery, UserAlertsResult } from '@/lib/actions/alerts.actions';

export type AlertsOverviewData = {
    result: UserAlertsResult | null;
    telegramStatus: TelegramStatus | null;
    recent: TriggeredAlertDelivery[];
    page?: AlertInboxMeta | null;
    inboxError?: boolean;
};

/** Plazo de la lectura de la lista en /alerts. Sin él, con el motor
 *  degradado la GET quedaba colgada y la página enseñaba «Cargando
 *  alertas…» permanente (verificado en vivo 2026-12-11; a las 16:11 la
 *  misma página había cargado 793 reglas en segundos). 15 s es generoso
 *  frente a una carga sana y está muy por debajo del cuelgue observado:
 *  al expirar, el fetch rechaza y AlertsManager pinta su error inline con
 *  reintento, como ante un HTTP 5xx. */
export const ALERTS_OVERVIEW_TIMEOUT_MS = 15_000;

type AlertPreview = Pick<AlertsOverviewData, 'telegramStatus' | 'recent'> & {
    result: Extract<UserAlertsResult, { ok: true }>;
};

/** Dos GET paralelas: mostrar pronto las reglas y una muestra, sin que
 *  su tamaño pueda convertirse en el recuento de la campana. No se guarda
 *  el avance en caché ni se publica si el total ya está listo. */
export async function fetchAlertsOverview(
    onPreview?: (preview: AlertPreview) => void,
): Promise<AlertsOverviewData & { result: UserAlertsResult }> {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), ALERTS_OVERVIEW_TIMEOUT_MS);
    try {
        const overview = fetch('/api/alerts/overview', { cache: 'no-store', signal: controller.signal });
        let pending = true;
        const inbox = fetchAlertInbox(0, true, controller.signal)
            .then((value) => ({ value }), (error: unknown) => ({ error }))
            .finally(() => { pending = false; });
        const res = await overview;
        if (!res.ok) throw new Error(`alerts overview http ${res.status}`);
        const body = (await res.json()) as { data?: AlertsOverviewData; error?: string | null };
        const { data } = body;
        if (body.error || !data?.result) {
            throw new Error(body.error ?? 'alerts overview: resultado ausente');
        }
        const { result, recent, telegramStatus } = data;
        if (!result.ok) return { result, telegramStatus, recent: [] };
        if (pending) onPreview?.({ result, telegramStatus, recent });
        const read = await inbox;
        if ('error' in read) {
            // Si el servidor retiró el acceso, descartar también la muestra.
            const status = read.error instanceof Error
                ? /^alert inbox http (401|403|429)$/.exec(read.error.message)?.[1] : undefined;
            if (status) throw new Error(`alerts overview http ${status}`);
            return { result, telegramStatus, recent, page: null, inboxError: true };
        }
        return { result, telegramStatus, ...read.value };
    } finally {
        clearTimeout(timeout);
        controller.abort();
    }
}
