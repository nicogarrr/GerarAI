import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getUserAlertsResult, getAlertInbox } from '@/lib/actions/alerts.actions';
import { getTelegramStatus } from '@/lib/actions/telegram.actions';
import { sectionResponse } from '@/lib/home/section-response';
import { createServerTimer } from '@/lib/home/server-timing';
import type { AlertsOverviewData } from '@/lib/alerts/alerts-overview-fetch';

// La primera página trae ya el resumen global, no un recuento de su muestra.

/** Lectura de montaje de AlertsManager (/alerts): alertas + estado de
 *  Telegram + disparadas recientes en UNA GET propia, leídas en paralelo en
 *  el servidor. Eran tres server actions de cliente, que se ejecutan EN
 *  SERIE (medido en prod 7-dic-2026: la página encadenaba 6 POSTs, ~3,4 s).
 *  Auth antes que nada. Degradación como la de la vista: Telegram → null y
 *  disparadas → []; el resultado de negocio !ok (session/forbidden/rate)
 *  viaja en data, y solo un throw de la lectura de alertas tumba la sección. */
async function getHandler() {
    const timer = createServerTimer();
    await requireAuthenticatedUser();
    timer.lap('auth');
    return sectionResponse<AlertsOverviewData>(
        async () => {
            const [result, telegramStatus, inbox] = await Promise.all([
                getUserAlertsResult(),
                getTelegramStatus().catch(() => null),
                getAlertInbox(0, true).catch(() => ({ recent: [], page: null, inboxError: true })),
            ]);
            return { result, telegramStatus, ...inbox };
        },
        { result: null, telegramStatus: null, recent: [] },
        timer,
    );
}

export const GET = withAuthErrors(getHandler);
