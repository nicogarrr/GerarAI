import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getUserAlertsResult } from '@/lib/actions/alerts.actions';
import { getTelegramStatus } from '@/lib/actions/telegram.actions';
import { sectionResponse } from '@/lib/home/section-response';
import { createServerTimer } from '@/lib/home/server-timing';
import type { AlertsOverviewData } from '@/lib/alerts/alerts-overview-fetch';

// Esta GET es deliberadamente ligera: reglas + estado de Telegram. La
// bandeja exacta (filas por revisar y contadores) se pide en paralelo
// por /inbox y se pinta en cuanto llega, sin esperar a esta lectura.

/** Lectura de montaje de AlertsManager (/alerts): reglas + estado de
 *  Telegram en UNA GET propia, leídas en paralelo en el servidor.
 *  Auth antes que nada. Degradación como la de la vista: Telegram → null;
 *  el resultado de negocio !ok (session/forbidden/rate) viaja en data, y
 *  solo un throw de la lectura de alertas tumba la sección.
 *
 *  Sin muestra de disparadas recientes: pedirla aquí lanzaba en el motor
 *  una segunda proyección (muestra de hasta 2.000 filas triadas) que
 *  competía por CPU con la bandeja exacta en paralelo y retrasaba justo
 *  los contadores que la pantalla espera («calculando…»), para pintar
 *  tres tarjetas provisionales que la bandeja sustituía al llegar.
 *  `recent` viaja vacío por compatibilidad del contrato; las filas y el
 *  total salen solo de /inbox, nunca de una muestra. */
async function getHandler() {
    const timer = createServerTimer();
    await requireAuthenticatedUser();
    timer.lap('auth');
    return sectionResponse<AlertsOverviewData>(
        async () => {
            const [result, telegramStatus] = await Promise.all([
                getUserAlertsResult(),
                getTelegramStatus().catch(() => null),
            ]);
            return { result, telegramStatus, recent: [] };
        },
        { result: null, telegramStatus: null, recent: [] },
        timer,
    );
}

export const GET = withAuthErrors(getHandler);
