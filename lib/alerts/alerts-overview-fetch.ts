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
    /** La bandeja exacta sigue en vuelo: el total aún no se afirma. */
    inboxPending?: boolean;
};

/** Llegada tardía de la bandeja exacta, sin bloquear reglas ni acciones. */
export type AlertsInboxArrival =
    | { recent: TriggeredAlertDelivery[]; page: AlertInboxMeta | null }
    | { inboxError: true }
    | { accessStatus: number };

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

/** Dos GET paralelas: reglas y muestra se devuelven en cuanto llegan; el
 *  total exacto (triar 4.641 abiertas) NO bloquea la página ni sus botones.
 *  Si la bandeja termina antes que el overview viaja en el retorno; si no,
 *  llega por onInbox. Nunca se cuenta la muestra como total. */
export async function fetchAlertsOverview(
    onPreview?: (preview: AlertPreview) => void,
    onInbox?: (arrival: AlertsInboxArrival) => void,
): Promise<AlertsOverviewData & { result: UserAlertsResult }> {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), ALERTS_OVERVIEW_TIMEOUT_MS);
    // Sin signal compartida: abortar el overview no debe matar la bandeja,
    // que tiene su propio plazo en fetchAlertInbox.
    let pending = true;
    const inbox = fetchAlertInbox(0, true)
        .then((value) => ({ value }), (error: unknown) => ({ error }))
        .finally(() => { pending = false; });
    try {
        const res = await fetch('/api/alerts/overview', { cache: 'no-store', signal: controller.signal });
        if (!res.ok) throw new Error(`alerts overview http ${res.status}`);
        const body = (await res.json()) as { data?: AlertsOverviewData; error?: string | null };
        const { data } = body;
        if (body.error || !data?.result) {
            throw new Error(body.error ?? 'alerts overview: resultado ausente');
        }
        const { result, recent, telegramStatus } = data;
        if (!result.ok) return { result, telegramStatus, recent: [] };
        if (pending) {
            onPreview?.({ result, telegramStatus, recent });
            void inbox.then((read) => {
                if ('error' in read) {
                    const status = read.error instanceof Error
                        ? /^alert inbox http (401|403|429)$/.exec(read.error.message)?.[1] : undefined;
                    onInbox?.(status ? { accessStatus: Number(status) } : { inboxError: true });
                    return;
                }
                onInbox?.(read.value);
            });
            return { result, telegramStatus, recent, page: null, inboxPending: true };
        }
        const read = await inbox;
        if ('error' in read) {
            const status = read.error instanceof Error
                ? /^alert inbox http (401|403|429)$/.exec(read.error.message)?.[1] : undefined;
            if (status) throw new Error(`alerts overview http ${status}`);
            return { result, telegramStatus, recent, page: null, inboxError: true };
        }
        return { result, telegramStatus, ...read.value };
    } finally {
        clearTimeout(timeout);
    }
}
