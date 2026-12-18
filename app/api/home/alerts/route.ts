import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getRecentTriggeredAlerts, getUserAlerts } from '@/lib/actions/alerts.actions';
import { getOpenAlertsCount } from '@/lib/alerts/open-count';
import { getTelegramStatus, getTelegramSubscriptions } from '@/lib/actions/telegram.actions';
import { getEmailAlertStatus } from '@/lib/actions/email-alerts.actions';
import { getPushStatus } from '@/lib/actions/push.actions';
import { summarizeAlertChannels, type AlertChannelSummary } from '@/lib/alerts/channel-status';
import { HOME_ALERT_AUXILIARY_MS, type HomeAlerts } from '@/lib/home/read-section';
import { withinBudget } from '@/lib/watchlist/read-budget';
import { sectionResponse } from '@/lib/home/section-response';
import { createServerTimer } from '@/lib/home/server-timing';

/** Filas de reglas que pinta la tarjeta del inicio (alerts.slice(0, 3)). */
const HOME_ALERT_RULES_PREVIEW = 3;

/** Un canal o la cola pueden llegar tarde sin tumbar la lectura principal.
 * Las esperas arrancan juntas: el presupuesto no se suma por canal. */
async function optionalRead<T>(promise: Promise<T>): Promise<T | null> {
    try {
        return (await withinBudget(promise, HOME_ALERT_AUXILIARY_MS)).value;
    } catch {
        return null;
    }
}

/**
 * Sección Alertas del inicio: total de reglas activas, las primeras 3 (lo único
 * que pinta la tarjeta) y las últimas 3 disparadas. Antes enviaba TODAS las
 * reglas (66 KB medidos con la cuenta de auditoría) para pintar un contador y 3
 * filas. `total` conserva el contador exacto; el orden de las 3 filas es el
 * mismo que antes (`rules.slice(0, 3)`).
 *
 * También viaja el estado REAL de canales (Telegram/correo/push), leído en
 * paralelo y degradando cada canal a «unknown» si su lectura cae: Inicio
 * enseñaba alertas críticas sin decir que ningún canal externo estaba
 * configurado y que solo quedaban en la app (auditoría 2026-12-14). Solo
 * estados, sin dirección de correo ni dispositivos. La semántica es la de
 * una alerta de precio (opt-in price_alert), la misma que el formulario.
 */
async function getHandler() {
    const timer = createServerTimer();
    const { id } = await requireAuthenticatedUser();
    timer.lap('auth');
    return sectionResponse<HomeAlerts>(
        () => Promise.all([
            getUserAlerts(),
            getRecentTriggeredAlerts(3),
            optionalRead(getTelegramStatus()),
            optionalRead(getTelegramSubscriptions()),
            optionalRead(getEmailAlertStatus()),
            optionalRead(getPushStatus()),
            // Conteo canónico de abiertas: LA MISMA lectura (y caché)
            // que la campana y el desglose que publica la bandeja.
            // Antes Inicio numeraba con el resumen de backlog
            // (actionRequired, alcance con reconocidas) y decía «3
            // requieren acción hoy» con la campana en 74 por revisar.
            // Si cae, null y la tarjeta conserva su texto de alcance
            // de muestra, sin inventar un total.
            optionalRead(getOpenAlertsCount(id)),
        ]).then(([rules, triggered, telegramStatus, telegramSubs, emailStatus, pushStatus, openCount]) => {
            const summary = summarizeAlertChannels(
                telegramStatus,
                { telegramSubs, emailStatus, pushStatus },
                'price_above',
            );
            // Solo estados: ni la dirección de correo ni el nº de
            // dispositivos hacen falta para pintar el aviso en Inicio.
            const channels: AlertChannelSummary = {
                ...summary,
                email: { state: summary.email.state, reason: summary.email.reason },
                push: { state: summary.push.state, reason: summary.push.reason },
            };
            return {
                rules: rules.slice(0, HOME_ALERT_RULES_PREVIEW),
                total: rules.length,
                triggered,
                channels,
                openCount: openCount ?? null,
            };
        }),
        { rules: [], total: 0, triggered: [], channels: null, openCount: null },
        timer,
    );
}

export const GET = withAuthErrors(getHandler);
