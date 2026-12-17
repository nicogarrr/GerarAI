import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getTelegramStatus, getTelegramSubscriptions } from '@/lib/actions/telegram.actions';
import { sectionResponse } from '@/lib/home/section-response';
import { createServerTimer } from '@/lib/home/server-timing';
import type { TelegramPanelWireData } from '@/lib/settings/telegram-panel-fetch';

/** Lectura de montaje del panel de Telegram en /settings: estado del canal y
 *  suscripciones en UNA GET propia, leídas en paralelo en el servidor. Eran
 *  dos server actions de cliente, que se ejecutan EN SERIE (medido en prod
 *  7-dic-2026: 2 POSTs seguidos de ~0,4 s — el segundo arrancaba justo al
 *  acabar el primero). Auth antes que nada; las suscripciones degradan a
 *  null como el catch(() => null) anterior y un fallo del estado tumba la
 *  sección como el Promise.all anterior. La action de estado conserva su
 *  caché de 30 s por usuario. */
async function getHandler() {
    const timer = createServerTimer();
    await requireAuthenticatedUser();
    timer.lap('auth');
    return sectionResponse<TelegramPanelWireData>(
        async () => {
            const [status, subscriptions] = await Promise.all([
                getTelegramStatus(),
                getTelegramSubscriptions().catch(() => null),
            ]);
            return { status, subscriptions };
        },
        { status: null, subscriptions: null },
        timer,
    );
}

export const GET = withAuthErrors(getHandler);
