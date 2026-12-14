import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getUserAlertsResult, getRecentTriggeredAlerts } from '@/lib/actions/alerts.actions';
import { getTelegramStatus } from '@/lib/actions/telegram.actions';
import { sectionResponse } from '@/lib/home/section-response';
import { createServerTimer } from '@/lib/home/server-timing';
import type { AlertsOverviewData } from '@/lib/alerts/alerts-overview-fetch';

// Trae margen para el triaje por defecto de AlertsManager (accionables
// primero, máximo 15 visibles y el resto plegado): con 10, una crítica
// podía quedar fuera tras avisos menores y la vista «por revisar»
// enseñaba menos de lo que el badge cuenta. El backend ya tria y pliega
// duplicados antes de paginar; pintar sigue acotado en el cliente.
const RECENT_LIMIT = 30;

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
    return sectionResponse(
        async () => {
            const [result, telegramStatus, recent] = await Promise.all([
                getUserAlertsResult(),
                getTelegramStatus().catch(() => null),
                getRecentTriggeredAlerts(RECENT_LIMIT).catch(() => [] as AlertsOverviewData['recent']),
            ]);
            return { result, telegramStatus, recent };
        },
        { result: null, telegramStatus: null, recent: [] } as AlertsOverviewData,
        timer,
    );
}

export const GET = withAuthErrors(getHandler);
