import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getAlertInbox, getRecentTriggeredAlerts, getUserAlerts } from '@/lib/actions/alerts.actions';
import { getOpenAlertsCount } from '@/lib/alerts/open-count';
import { getTelegramStatus, getTelegramSubscriptions } from '@/lib/actions/telegram.actions';
import { getEmailAlertStatus } from '@/lib/actions/email-alerts.actions';
import { getPushStatus } from '@/lib/actions/push.actions';
import { summarizeAlertChannels, type AlertChannelSummary } from '@/lib/alerts/channel-status';
import { HOME_ALERT_AUXILIARY_MS, type HomeAlerts } from '@/lib/home/read-section';
import { withinBudget } from '@/lib/watchlist/read-budget';
import { sectionResponse } from '@/lib/home/section-response';
import { filterInboxActionableEvents } from '@/lib/alerts/deep-link';
import { createServerTimer } from '@/lib/home/server-timing';

/** Filas de reglas que pinta la tarjeta del inicio (alerts.slice(0, 3)). */
const HOME_ALERT_RULES_PREVIEW = 3;
/**
 * Página de la bandeja que viaja a Inicio (la misma primera página de
 * /alerts, INBOX_PAGE_SIZE): la tarjeta pinta las 3 primeras de la
 * cola canónica (alertInboxQueue: mismo criterio, orden y head que la
 * bandeja, titular incluido y sin retirar lo pendiente de titular).
 * Recortar a 3 en el servidor dejaba la cola en 1-2 filas cuando el
 * cliente plegaba duplicados de la muestra de reserva sin relleno;
 * con la página entera el relleno sale de la misma cola.
 */
const HOME_ALERT_QUEUE_PAGE = 15;
/**
 * Presupuesto de la cola exacta: la sección entera corta a los 8 s en
 * cliente (HOME_SECTION_TIMEOUT_MS) y reglas/canales corren en
 * paralelo, así que la cola puede esperar más que un canal auxiliar
 * (2 s). Con 2 s, una proyección en caliente pero contendida (2-6 s)
 * caía a la muestra reciente y Inicio enseñaba otra cola que la
 * bandeja aunque el dato exacto llegaba justo después.
 */
const HOME_ALERT_QUEUE_MS = 6_000;
/**
 * Plazo total de la sección en servidor, bajo el corte de 8 s del
 * cliente (HOME_SECTION_TIMEOUT_MS): reglas y muestra de reserva no
 * tenían tope y, tras agotar los 6 s de la cola, la respuesta llegaba
 * pasada la ventana del cliente en la primera carga en frío —error en
 * Inicio y dato al reintentar, con la caché ya caliente—. Lo cortado
 * sigue en vuelo y calienta la siguiente lectura.
 */
const HOME_ALERT_SECTION_MS = 7_000;

/** Un canal o la cola pueden llegar tarde sin tumbar la lectura principal.
 * Las esperas arrancan juntas: el presupuesto no se suma por canal. */
async function optionalRead<T>(promise: Promise<T>, ms = HOME_ALERT_AUXILIARY_MS): Promise<T | null> {
    try {
        return (await withinBudget(promise, ms)).value;
    } catch {
        return null;
    }
}

/**
 * Cola prioritaria de Inicio = primeras filas de la bandeja «por
 * revisar» (misma página, mismo orden y mismo filtro del servidor) y
 * contador canónico de esa misma proyección: filas y cifra no pueden
 * venir de lecturas distintas. Antes Inicio pintaba una muestra de
 * disparadas recientes (cualquier estado/severidad, recorte propio) y
 * numeraba con otra lectura, así que su cola no coincidía con la
 * bandeja aunque el contador ya fuera el canónico.
 *
 * La proyección exacta en frío puede tardar más que el presupuesto de
 * la cola: si no llega a tiempo (o el motor anterior no trae página),
 * se cae a la muestra reciente y al conteo canónico compartido con la
 * campana, sin inventar un total. La lectura en vuelo sigue calentando
 * la caché para la siguiente carga.
 *
 * El conteo canónico arranca EN PARALELO con la bandeja, no tras su
 * timeout: en serie, el total de Inicio pagaba el presupuesto entero
 * de la cola (2 s, ahora 6 s) antes de empezar a leerse y llegaba
 * tarde o nulo aunque la campana ya lo tenía en caché compartida. Si
 * la bandeja llega, manda su openCount (misma proyección que las
 * filas); el conteo paralelo solo numera el fallback.
 */
async function readAlertQueue(userId: string) {
    const startedAt = Date.now();
    const remainingMs = () => Math.max(0, HOME_ALERT_SECTION_MS - (Date.now() - startedAt));
    const openCountRead = optionalRead(getOpenAlertsCount(userId), HOME_ALERT_QUEUE_MS);
    const inbox = await optionalRead(getAlertInbox(0, true), HOME_ALERT_QUEUE_MS);
    if (inbox?.page) {
        return {
            triggered: inbox.recent.slice(0, HOME_ALERT_QUEUE_PAGE),
            openCount: inbox.page.openCount,
            // Fecha de la proyección que trae filas y contador: sin
            // ella Inicio mezclaba una cola fechada (stale) con reglas
            // frescas sin declararlo, y el total parecía inestable
            // entre cargas.
            queueAsOf: inbox.page.asOf,
            queueStale: inbox.page.stale,
        };
    }
    // La muestra de reserva comparte el plazo de la sección: sin tope
    // sumaba su espera a los 6 s de la cola y la primera carga moría
    // en el corte del cliente aunque reglas y conteo ya estuvieran.
    const [triggered, openCount] = await Promise.all([
        optionalRead(getRecentTriggeredAlerts(HOME_ALERT_QUEUE_PAGE), remainingMs()),
        openCountRead,
    ]);
    // La muestra de reserva es «recientes» sin filtrar (cualquier
    // estado/severidad): pintarla tal cual enseñaba en Inicio avisos
    // que no existen en Accionables (re-test 2026-12-20: al pulsar,
    // la bandeja no contenía el aviso). Solo viaja lo que cumple el
    // mismo criterio que la bandeja «por revisar» del servidor, y se
    // declara degradada (stale sin fecha) para no mezclarla con el
    // contador como si fuera la misma foto exacta.
    return {
        triggered: filterInboxActionableEvents(triggered ?? []),
        openCount: openCount ?? null,
        queueAsOf: null,
        queueStale: true,
    };
}

/** Reglas con el plazo de la sección: colgadas, error de timeout
 *  (reintentable en primera carga) en vez de una respuesta que el
 *  cliente ya descartó por su corte de 8 s. */
async function readAlertRules() {
    const { value, timedOut } = await withinBudget(getUserAlerts(), HOME_ALERT_SECTION_MS);
    if (timedOut || !value) throw new Error('alert rules timeout');
    return value;
}

/**
 * Sección Alertas del inicio: total de reglas activas, las primeras 3 (lo único
 * que pinta la tarjeta) y la cola prioritaria de la bandeja. Antes enviaba
 * TODAS las reglas (66 KB medidos con la cuenta de auditoría) para pintar un
 * contador y 3 filas. `total` conserva el contador exacto; el orden de las 3
 * filas es el mismo que antes (`rules.slice(0, 3)`).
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
            readAlertRules(),
            readAlertQueue(id),
            optionalRead(getTelegramStatus()),
            optionalRead(getTelegramSubscriptions()),
            optionalRead(getEmailAlertStatus()),
            optionalRead(getPushStatus()),
        ]).then(([rules, queue, telegramStatus, telegramSubs, emailStatus, pushStatus]) => {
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
                triggered: queue.triggered,
                channels,
                openCount: queue.openCount,
                queueAsOf: queue.queueAsOf,
                queueStale: queue.queueStale,
            };
        }),
        { rules: [], total: 0, triggered: [], channels: null, openCount: null, queueAsOf: null, queueStale: false },
        timer,
    );
}

export const GET = withAuthErrors(getHandler);
