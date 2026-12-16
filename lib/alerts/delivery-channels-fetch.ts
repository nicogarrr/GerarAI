import type { TelegramSubscription } from '@/lib/actions/telegram.actions';
import type { EmailAlertStatus } from '@/lib/actions/email-alerts.actions';
import type { PushStatus } from '@/lib/actions/push.actions';

export type DeliveryChannelsData = {
    /** Bot disponible para chats personales; no acredita vínculo ni entrega. null si no se pudo comprobar. */
    telegramConfigured?: boolean | null;
    telegramSubs: TelegramSubscription[] | null;
    emailStatus: EmailAlertStatus | null;
    pushStatus: PushStatus | null;
};

// Los tres consumidores (panel de canales, correo y push) montan a la vez:
// comparten la petición EN VUELO, sin caché una vez resuelta, para que una
// recarga tras mutación siempre pida datos frescos. Un rechazo no envenena
// la siguiente llamada: al no haber promesa en vuelo se vuelve a pedir.
let inflight: Promise<DeliveryChannelsData> | null = null;

/** Plazo de la lectura de canales en /alerts. Sin él, con el motor
 *  degradado la GET quedaba colgada y el panel enseñaba «Consultando
 *  estado…» y esqueletos sin error ni reintento durante más de 35 s
 *  (verificado en vivo 2026-12-11; a las 16:11 la misma página había
 *  cargado en segundos). 15 s es generoso frente a una carga sana y está
 *  muy por debajo del cuelgue observado: al expirar, el fetch rechaza y
 *  cada consumidor pinta su error con reintento, como ante un HTTP 5xx. */
export const DELIVERY_CHANNELS_TIMEOUT_MS = 15_000;

/** Lectura de montaje de los canales de entrega en /alerts: UNA GET propia
 *  (Telegram + correo + push en paralelo en el servidor) en vez de las tres
 *  server actions de cliente, que se ejecutan EN SERIE (medido en prod,
 *  7-dic-2026: la página encadenaba 6 POSTs, ~3,4 s). Lanza ante error de
 *  sección, HTTP o timeout; un canal ausente llega como null y lo trata su
 *  componente, como el catch que cada uno ya tenía. */
export function fetchDeliveryChannels({ fresh = false } = {}): Promise<DeliveryChannelsData> {
    // Antes de activar preferencias no sirve una petición iniciada antes
    // del clic: el usuario podría haber desvinculado el chat en otra pestaña.
    if (!inflight || fresh) {
        const request: Promise<DeliveryChannelsData> = (async () => {
            const controller = new AbortController();
            const timeout = setTimeout(() => controller.abort(), DELIVERY_CHANNELS_TIMEOUT_MS);
            try {
                const res = await fetch('/api/alerts/delivery-channels', { cache: 'no-store', signal: controller.signal });
                if (!res.ok) throw new Error(`delivery channels http ${res.status}`);
                const body = (await res.json()) as { data?: DeliveryChannelsData; error?: string | null };
                if (body.error || !body.data) {
                    // Diagnóstico interno, nunca copy de pantalla: los tres
                    // consumidores ignoran el error y muestran su mensaje
                    // traducido (telegramErrorLoad / errorLoad / loadFailed).
                    throw new Error(body.error ?? 'delivery channels: data missing');
                }
                return body.data;
            } finally {
                clearTimeout(timeout);
            }
        })().finally(() => {
            if (inflight === request) inflight = null;
        });
        inflight = request;
    }
    return inflight;
}
