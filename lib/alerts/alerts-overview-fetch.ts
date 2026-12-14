import type { TelegramStatus } from '@/lib/actions/telegram.actions';
import type { AlertInboxMeta } from '@/lib/alerts/inbox';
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

/** Lectura de montaje de AlertsManager en /alerts: UNA GET propia (alertas,
 *  Telegram y disparadas en paralelo en el servidor) en vez de las tres
 *  server actions de cliente, que se ejecutan EN SERIE (medido en prod,
 *  7-dic-2026: la página encadenaba 6 POSTs, ~3,4 s). Lanza ante error de
 *  sección, HTTP, timeout o resultado ausente: la vista pinta su error
 *  inline con reintento, igual que cuando la action rechazaba. */
export async function fetchAlertsOverview(): Promise<AlertsOverviewData & { result: UserAlertsResult }> {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), ALERTS_OVERVIEW_TIMEOUT_MS);
    try {
        const res = await fetch('/api/alerts/overview', { cache: 'no-store', signal: controller.signal });
        if (!res.ok) throw new Error(`alerts overview http ${res.status}`);
        const body = (await res.json()) as { data?: AlertsOverviewData; error?: string | null };
        const { data } = body;
        if (body.error || !data || !data.result) {
            throw new Error(body.error ?? 'alerts overview: resultado ausente');
        }
        // `result` ya no es null: el tipo de retorno lo declara para la vista.
        return { ...data, result: data.result };
    } finally {
        clearTimeout(timeout);
    }
}
