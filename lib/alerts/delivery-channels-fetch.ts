import type { TelegramSubscription } from '@/lib/actions/telegram.actions';
import type { EmailAlertStatus } from '@/lib/actions/email-alerts.actions';
import type { PushStatus } from '@/lib/actions/push.actions';

export type DeliveryChannelsData = {
    telegramSubs: TelegramSubscription[] | null;
    emailStatus: EmailAlertStatus | null;
    pushStatus: PushStatus | null;
};

// Los tres consumidores (panel de canales, correo y push) montan a la vez:
// comparten la petición EN VUELO, sin caché una vez resuelta, para que una
// recarga tras mutación siempre pida datos frescos. Un rechazo no envenena
// la siguiente llamada: al no haber promesa en vuelo se vuelve a pedir.
let inflight: Promise<DeliveryChannelsData> | null = null;

/** Lectura de montaje de los canales de entrega en /alerts: UNA GET propia
 *  (Telegram + correo + push en paralelo en el servidor) en vez de las tres
 *  server actions de cliente, que se ejecutan EN SERIE (medido en prod,
 *  7-dic-2026: la página encadenaba 6 POSTs, ~3,4 s). Lanza ante error de
 *  sección o HTTP; un canal ausente llega como null y lo trata su
 *  componente, como el catch que cada uno ya tenía. */
export function fetchDeliveryChannels(): Promise<DeliveryChannelsData> {
    if (!inflight) {
        inflight = (async () => {
            const res = await fetch('/api/alerts/delivery-channels', { cache: 'no-store' });
            if (!res.ok) throw new Error(`delivery channels http ${res.status}`);
            const body = (await res.json()) as { data?: DeliveryChannelsData; error?: string | null };
            if (body.error || !body.data) {
                // Diagnóstico interno, nunca copy de pantalla: los tres
                // consumidores ignoran el error y muestran su mensaje
                // traducido (telegramErrorLoad / errorLoad / loadFailed).
                throw new Error(body.error ?? 'delivery channels: data missing');
            }
            return body.data;
        })().finally(() => { inflight = null; });
    }
    return inflight;
}
