import type { TelegramStatus } from '@/lib/actions/telegram.actions';
import type { TriggeredAlertDelivery, UserAlertsResult } from '@/lib/actions/alerts.actions';

export type AlertsOverviewData = {
    result: UserAlertsResult | null;
    telegramStatus: TelegramStatus | null;
    recent: TriggeredAlertDelivery[];
};

/** Lectura de montaje de AlertsManager en /alerts: UNA GET propia (alertas,
 *  Telegram y disparadas en paralelo en el servidor) en vez de las tres
 *  server actions de cliente, que se ejecutan EN SERIE (medido en prod,
 *  7-dic-2026: la página encadenaba 6 POSTs, ~3,4 s). Lanza ante error de
 *  sección, HTTP o resultado ausente: la vista pinta su error inline con
 *  reintento, igual que cuando la action rechazaba. */
export async function fetchAlertsOverview(): Promise<AlertsOverviewData & { result: UserAlertsResult }> {
    const res = await fetch('/api/alerts/overview', { cache: 'no-store' });
    if (!res.ok) throw new Error(`alerts overview http ${res.status}`);
    const body = (await res.json()) as { data?: AlertsOverviewData; error?: string | null };
    const { data } = body;
    if (body.error || !data || !data.result) {
        throw new Error(body.error ?? 'alerts overview: resultado ausente');
    }
    // `result` ya no es null: el tipo de retorno lo declara para la vista.
    return { ...data, result: data.result };
}
