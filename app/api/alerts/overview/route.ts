import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getUserAlertsResult, getRecentTriggeredAlerts } from '@/lib/actions/alerts.actions';
import { getTelegramStatus } from '@/lib/actions/telegram.actions';
import { sectionResponse } from '@/lib/home/section-response';
import { createServerTimer } from '@/lib/home/server-timing';
import type { AlertsOverviewData } from '@/lib/alerts/alerts-overview-fetch';

// Esta GET es deliberadamente ligera. La bandeja exacta se pide en
// paralelo por /inbox; aquí no se espera su proyección ni se cuentan filas.
const PREVIEW_SIZE = 3;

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
            const [result, telegramStatus, recent] = await Promise.all([
                getUserAlertsResult(),
                getTelegramStatus().catch(() => null),
                getRecentTriggeredAlerts(PREVIEW_SIZE).catch(() => []),
            ]);
            return { result, telegramStatus, recent };
        },
        { result: null, telegramStatus: null, recent: [] },
        timer,
    );
}

export const GET = withAuthErrors(getHandler);
