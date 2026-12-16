import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getTelegramStatus, getTelegramSubscriptions } from '@/lib/actions/telegram.actions';
import { getEmailAlertStatus } from '@/lib/actions/email-alerts.actions';
import { getPushStatus } from '@/lib/actions/push.actions';
import { sectionResponse } from '@/lib/home/section-response';
import { createServerTimer } from '@/lib/home/server-timing';
import { personalTelegramBotAvailable } from '@/lib/alerts/channel-status';
import type { DeliveryChannelsData } from '@/lib/alerts/delivery-channels-fetch';

/** Lectura de montaje del panel de canales de /alerts (Telegram + correo +
 *  push) en UNA GET propia, leída en paralelo en el servidor y compartida
 *  por los tres consumidores vía fetchDeliveryChannels. Eran tres server
 *  actions de cliente, que se ejecutan EN SERIE (medido en prod 7-dic-2026:
 *  la página encadenaba 6 POSTs, ~3,4 s). Auth antes que nada; cada canal
 *  degrada a null sin tumbar los demás, como los catch de cada componente. */
async function getHandler() {
    const timer = createServerTimer();
    await requireAuthenticatedUser();
    timer.lap('auth');
    return sectionResponse<DeliveryChannelsData>(
        async () => {
            const [telegramStatus, telegramSubs, emailStatus, pushStatus] = await Promise.all([
                // Misma lectura por usuario que /overview; un chat guardado
                // no acredita la configuración del servidor ni una entrega.
                getTelegramStatus().catch(() => null),
                getTelegramSubscriptions().catch(() => null),
                getEmailAlertStatus().catch(() => null),
                getPushStatus().catch(() => null),
            ]);
            return { telegramConfigured: personalTelegramBotAvailable(telegramStatus), telegramSubs, emailStatus, pushStatus };
        },
        { telegramConfigured: null, telegramSubs: null, emailStatus: null, pushStatus: null },
        timer,
    );
}

export const GET = withAuthErrors(getHandler);
