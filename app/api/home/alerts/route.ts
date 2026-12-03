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

/** Sección Alertas del inicio: reglas activas + últimas 3 disparadas. */
async function getHandler() {
    const timer = createServerTimer();
    await timer.measure('auth', requireAuthenticatedUser);
    return sectionResponse(
        () => Promise.all([getUserAlerts(), getRecentTriggeredAlerts(3)]).then(([rules, triggered]) => ({ rules, triggered })),
        { rules: [] as Alert[], triggered: [] as TriggeredAlertDelivery[] },
        timer,
    );
}

export const GET = withAuthErrors(getHandler);
