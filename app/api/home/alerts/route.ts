import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import {
    getRecentTriggeredAlerts,
    getUserAlerts,
    type Alert,
    type TriggeredAlertDelivery,
} from '@/lib/actions/alerts.actions';
import { sectionResponse } from '@/lib/home/section-response';
import { createServerTimer } from '@/lib/home/server-timing';

/** Filas de reglas que pinta la tarjeta del inicio (alerts.slice(0, 3)). */
const HOME_ALERT_RULES_PREVIEW = 3;

/**
 * Sección Alertas del inicio: total de reglas activas, las primeras 3 (lo único
 * que pinta la tarjeta) y las últimas 3 disparadas. Antes enviaba TODAS las
 * reglas (66 KB medidos con la cuenta de auditoría) para pintar un contador y 3
 * filas. `total` conserva el contador exacto; el orden de las 3 filas es el
 * mismo que antes (`rules.slice(0, 3)`).
 */
async function getHandler() {
    const timer = createServerTimer();
    await requireAuthenticatedUser();
    timer.lap('auth');
    return sectionResponse(
        () => Promise.all([getUserAlerts(), getRecentTriggeredAlerts(3)]).then(([rules, triggered]) => ({
            rules: rules.slice(0, HOME_ALERT_RULES_PREVIEW),
            total: rules.length,
            triggered,
        })),
        { rules: [] as Alert[], total: 0, triggered: [] as TriggeredAlertDelivery[] },
        timer,
    );
}

export const GET = withAuthErrors(getHandler);
