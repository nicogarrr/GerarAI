import type { TelegramStatus } from '@/lib/actions/telegram.actions';
import { ALERTS_READ_TIMEOUT_MS, type AlertInboxMeta } from '@/lib/alerts/inbox';
import { fetchAlertInbox } from '@/lib/alerts/alerts-inbox-fetch';
import type { TriggeredAlertDelivery, UserAlertsResult } from '@/lib/actions/alerts.actions';

export type AlertsOverviewData = {
    result: UserAlertsResult | null;
    telegramStatus: TelegramStatus | null;
    recent: TriggeredAlertDelivery[];
    page?: AlertInboxMeta | null;
    inboxError?: boolean;
    /** La bandeja exacta sigue en vuelo: el total aún no se afirma. */
    inboxPending?: boolean;
    /** La bandeja ya llegó por onInbox antes que el overview: el retorno
     *  trae la muestra y NO debe pisar la bandeja exacta ya pintada. */
    inboxDelivered?: boolean;
};

/** Llegada de la bandeja exacta, sin bloquear reglas ni acciones. */
export type AlertsInboxArrival =
    | { recent: TriggeredAlertDelivery[]; page: AlertInboxMeta | null }
    | { inboxError: true }
    | { accessStatus: number };

/** Plazo de la lectura de la lista en /alerts. Sin él, con el motor
 *  degradado la GET quedaba colgada y la página enseñaba «Cargando
 *  alertas…» permanente (verificado en vivo 2026-12-11). Es el mismo
 *  presupuesto que la bandeja (ALERTS_READ_TIMEOUT_MS): reglas y
 *  muestra también leen del motor con el tope de 30 s en servidor, y
 *  abortar a los 15 s descartaba respuestas válidas tardías dejando
 *  error de carga aunque el dato llegaba. Al expirar, el fetch rechaza
 *  y AlertsManager pinta su error inline con reintento, como ante un
 *  HTTP 5xx. La bandeja va en paralelo con su propio plazo. */
export const ALERTS_OVERVIEW_TIMEOUT_MS = ALERTS_READ_TIMEOUT_MS;

type AlertPreview = Pick<AlertsOverviewData, 'telegramStatus' | 'recent'> & {
    result: Extract<UserAlertsResult, { ok: true }>;
};

function arrivalOf(read: { value: { recent: TriggeredAlertDelivery[]; page: AlertInboxMeta | null } } | { error: unknown }): AlertsInboxArrival {
    if ('error' in read) {
        const status = read.error instanceof Error
            ? /^alert inbox http (401|403|429)$/.exec(read.error.message)?.[1] : undefined;
        return status ? { accessStatus: Number(status) } : { inboxError: true };
    }
    return read.value;
}

/** Dos GET paralelas y ninguna bloquea a la otra: la que llega primero
 *  se pinta primero. Antes, si el overview (741 reglas) tardaba con el
 *  motor degradado, la bandeja exacta ya llegada esperaba en silencio
 *  hasta que el overview resolvía o expiraba a los 15 s. Ahora la
 *  bandeja se entrega por onInbox en cuanto llega, y el retorno del
 *  overview declara inboxDelivered para que la muestra no la pise.
 *  Nunca se cuenta la muestra como total. */
export async function fetchAlertsOverview(
    onPreview?: (preview: AlertPreview) => void,
    onInbox?: (arrival: AlertsInboxArrival) => void,
    // Búsqueda vigente al recargar (p. ej. ?q= al montar o refresco con
    // filtro puesto): la bandeja exacta llega ya filtrada en servidor,
    // no sin filtrar pisando la vista buscada.
    search = '',
): Promise<AlertsOverviewData & { result: UserAlertsResult }> {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), ALERTS_OVERVIEW_TIMEOUT_MS);
    // Sin signal compartida: abortar el overview no debe matar la bandeja,
    // que tiene su propio plazo en fetchAlertInbox.
    let pending = true;
    // Holder y no `let`: la asignación ocurre en el .then de la bandeja y
    // TS estrechaba la variable a null (nunca ve la asignación del closure),
    // dejando `delivered` en never al leer accessStatus.
    const inboxState: { delivered: AlertsInboxArrival | null; deniedStatus: 401 | 403 | null } = { delivered: null, deniedStatus: null };
    const inbox = fetchAlertInbox(0, true, undefined, search)
        .then((value) => ({ value }), (error: unknown) => {
            const arrival = arrivalOf({ error });
            if ('accessStatus' in arrival && (arrival.accessStatus === 401 || arrival.accessStatus === 403)) {
                inboxState.deniedStatus = arrival.accessStatus;
            }
            return { error };
        })
        .finally(() => { pending = false; });
    if (onInbox) {
        void inbox.then((read) => {
            // Entregar también si el overview ya resolvió o falló antes:
            // descartar la bandeja exacta porque reglas tardó menos (o
            // expiró) dejaba la página sin total y la campana en blanco
            // hasta el siguiente refresco, con el dato ya en la mano. La
            // secuencia del gestor descarta llegadas de cargas superadas.
            if (inboxState.delivered) return;
            inboxState.delivered = arrivalOf(read);
            onInbox(inboxState.delivered);
        });
    }
    try {
        const res = await fetch('/api/alerts/overview', { cache: 'no-store', signal: controller.signal });
        if (!res.ok) throw new Error(`alerts overview http ${res.status}`);
        const body = (await res.json()) as { data?: AlertsOverviewData; error?: string | null };
        const { data } = body;
        if (body.error || !data?.result) {
            throw new Error(body.error ?? 'alerts overview: resultado ausente');
        }
        const { result, recent, telegramStatus } = data;
        // Un overview degradado en HTTP 200 no confirma acceso a la bandeja.
        if (inboxState.deniedStatus) throw new Error(`alerts overview http ${inboxState.deniedStatus}`);
        if (!result.ok) {
            // La bandeja puede seguir en vuelo y llegar por onInbox: se
            // declara pendiente para que la vista no dé el total por
            // cerrado (ni apague «Calculando…») antes de esa llegada.
            return {
                result, telegramStatus, recent: [],
                ...(pending && !inboxState.delivered ? { inboxPending: true } : {}),
                ...(inboxState.delivered && 'inboxError' in inboxState.delivered ? { inboxError: true } : {}),
            };
        }
        if (inboxState.delivered) {
            // La bandeja ya se pintó: ni preview con la muestra ni un
            // segundo onInbox. Un acceso retirado sigue mandando.
            if ('accessStatus' in inboxState.delivered) {
                throw new Error(`alerts overview http ${inboxState.delivered.accessStatus}`);
            }
            return {
                result, telegramStatus, recent, page: null,
                inboxPending: true, inboxDelivered: true,
                ...('inboxError' in inboxState.delivered ? { inboxError: true } : {}),
            };
        }
        if (pending) {
            onPreview?.({ result, telegramStatus, recent });
            void inbox.then((read) => {
                if (inboxState.delivered) return;
                inboxState.delivered = arrivalOf(read);
                onInbox?.(inboxState.delivered);
            });
            return { result, telegramStatus, recent, page: null, inboxPending: true };
        }
        const read = await inbox;
        inboxState.delivered = arrivalOf(read);
        if ('error' in read) {
            const status = read.error instanceof Error
                ? /^alert inbox http (401|403|429)$/.exec(read.error.message)?.[1] : undefined;
            if (status) throw new Error(`alerts overview http ${status}`);
            return { result, telegramStatus, recent, page: null, inboxError: true };
        }
        return { result, telegramStatus, ...read.value };
    } catch (error) {
        // Si ya llegó una denegación de esta misma lectura, una caída o
        // timeout tardío del overview no la borra. Su propio 401/403 sí
        // es evidencia de acceso más reciente. No esperamos la bandeja
        // si aún sigue en vuelo, ni cambiamos el 429 por sí solo.
        const overviewDenied = error instanceof Error && /^alerts overview http (401|403)$/.test(error.message);
        if (inboxState.deniedStatus && !overviewDenied) throw new Error(`alerts overview http ${inboxState.deniedStatus}`);
        throw error;
    } finally {
        clearTimeout(timeout);
    }
}
