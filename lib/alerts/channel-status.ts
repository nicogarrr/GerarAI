import type { EmailAlertStatus } from '@/lib/actions/email-alerts.actions';
import type { PushStatus } from '@/lib/actions/push.actions';
import type { TelegramStatus, TelegramSubscription } from '@/lib/actions/telegram.actions';
import type { DeliveryChannelsData } from '@/lib/alerts/delivery-channels-fetch';
import type { AlertType } from '@/lib/actions/alerts.actions';

/**
 * Estado REAL de cada canal de entrega para una alerta que se está creando,
 * leído de los mismos datos que el panel «Canales de entrega» de Ajustes
 * (una sola GET a /api/alerts/delivery-channels + el estado de Telegram de
 * /api/alerts/overview). Nada se inventa: sin dato, el canal queda
 * «unknown» y la vista lo dice en vez de prometer una entrega.
 *
 * Modelo de entrega (backend, data-engine):
 * - «en la app» siempre entrega: el disparo queda registrado y visible en
 *   /alerts. Es el canal obligatorio de una regla.
 * - Telegram: aunque la regla solo incluya in_app, dispatch añade el canal
 *   si el usuario tiene un vínculo vigente y dio permiso para ese evento
 *   antes del aviso. El chat de la instancia no es un destino alternativo.
 * - Correo y push NO son canales de regla: el motor los añade al disparar
 *   solo si el usuario tiene el opt-in activo para el tipo de evento
 *   (price_alert o thesis_broken) y el servidor puede enviar (SMTP o webhook para el correo;
 *   dispositivo registrado para push). Sin fila de preferencia activa no hay
 *   entrega, y una preferencia activada DESPUÉS de crear la alerta no cubre
 *   avisos anteriores (alert_after_opt_in).
 * - Noticias y resultados no tienen tipo de evento externo en el backend
 *   (outbound_alerts.event_type devuelve None): solo llegan en la app, por
 *   diseño, no por falta de configuración.
 */

/** La configuración global incluye un chat de instancia. Las alertas
 * personales solo necesitan el bot operativo; vínculo y permiso se leen
 * por separado. Sin estado comprobable, no se anuncian como operativas. */
export function personalTelegramBotAvailable(status: TelegramStatus | null): boolean | null {
    if (!status) return null;
    const { enabled, has_bot_token: token } = status;
    if (enabled === false || token === false) return false;
    if (enabled === true && token === true) return true;
    // Compatibilidad con respuestas reducidas que solo incluían configured.
    if (enabled === undefined && token === undefined && typeof status.configured === 'boolean') {
        return status.configured;
    }
    return null;
}

/** El motor repite el único vínculo privado vigente en cada preferencia.
 * Nunca combinar el permiso de una fila con el destino de otra. */
export function privateTelegramChatId(subs: TelegramSubscription[] | null): string | null {
    const id = subs?.[0]?.chat_id;
    return typeof id === 'string' && /^[1-9][0-9]{0,19}$/.test(id)
        && subs?.every(sub => sub?.chat_id === id) ? id : null;
}

export type AlertChannelState = 'on' | 'off' | 'unknown';

export type AlertChannelReason =
    | 'on'
    | 'unknown'
    | 'server'
    | 'unlinked'
    | 'unbound'
    | 'devices'
    | 'disabled'
    | 'typeOnlyApp';

/**
 * ¿Los tres canales externos apagados por configuración del SERVIDOR? Una
 * sola decisión para el panel y el resumen: exige un false EXPLÍCITO en
 * Telegram, correo y push. Un valor ausente, undefined o malformado es
 * «desconocido», nunca «apagado por el servidor».
 */
export function deliveryChannelsAllServerOff(
    telegramConfigured: boolean | null | undefined,
    delivery: DeliveryChannelsData | null,
): boolean {
    return (
        telegramConfigured === false &&
        delivery?.emailStatus?.smtp === false &&
        delivery?.pushStatus?.enabled === false
    );
}

export type AlertChannelInfo = {
    state: AlertChannelState;
    reason: AlertChannelReason;
    /** Dirección de correo cuando el canal está activo (solo correo). */
    email?: string | null;
    /** Dispositivos push registrados (solo push). */
    devices?: number;
};

export type AlertChannelSummary = {
    inApp: AlertChannelInfo;
    telegram: AlertChannelInfo;
    email: AlertChannelInfo;
    push: AlertChannelInfo;
    /** Al menos un canal externo (Telegram, correo o push) entregaría. */
    hasActiveOutbound: boolean;
    /** Los tres canales externos tienen estado conocido (sin «unknown»). */
    allKnown: boolean;
    /** El tipo elegido no tiene canal externo por diseño (solo en la app). */
    typeOnlyApp: boolean;
    /** Los tres canales externos apagados por configuración del SERVIDOR:
     *  desde la cuenta no hay nada que activar; el siguiente paso es del
     *  administrador de la instancia (variables de entorno), no del usuario. */
    allServerOff: boolean;
};

/**
 * Alcance de canal de las reglas que el usuario TIENE, no de un tipo
 * supuesto: el aviso de la lista se calculaba siempre como
 * «price_above», así que con solo reglas de noticias/resultados (sin
 * canal externo por diseño) decía «sin canal activo» y mandaba a
 * activar canales que nunca entregarían esas reglas; y al revés,
 * prometía Telegram/correo/push para reglas que solo viven en la app.
 * - 'external': alguna regla de precio o de tesis (evento externo).
 * - 'app_only': hay reglas, pero todas de noticias/resultados.
 * - 'none': sin reglas, nada que afirmar.
 */
export type RulesChannelScope = 'external' | 'app_only' | 'none';

type ChannelRule = { type: AlertType | 'thesis_invalidation'; ruleType?: string };
type RuleEvent = 'price_alert' | 'thesis_broken';

// Misma clasificación que outbound_alerts.event_type. En reglas de tesis
// antiguas el tipo visible podía ser un marcador de precio.
function ruleEvent(rule: ChannelRule): RuleEvent | null {
    const kind = rule.ruleType ?? rule.type;
    if (kind === 'thesis_invalidation') return 'thesis_broken';
    if (kind === 'price_above' || kind === 'price_below' || kind === 'price_change') return 'price_alert';
    return null;
}

export function rulesChannelScope(rules: ReadonlyArray<ChannelRule>): RulesChannelScope {
    if (rules.length === 0) return 'none';
    return rules.some(rule => ruleEvent(rule) !== null) ? 'external' : 'app_only';
}

/** Una lectura por familia, aunque la lista tenga cientos de reglas.
 * Si hay noticias/resultados, acotar también el título de la fila de precio. */
export function ruleChannelSummaries(
    rules: ReadonlyArray<ChannelRule>,
    telegramStatus: TelegramStatus | null,
    delivery: DeliveryChannelsData | null,
) {
    const events = new Set(rules.map(ruleEvent));
    return (['price_alert', 'thesis_broken'] as const)
        .filter(event => events.has(event))
        .map(event => ({
            event,
            scoped: events.size > 1 || event === 'thesis_broken',
            summary: summarizeEventChannels(telegramStatus, delivery, event),
        }));
}

const OFF = (reason: AlertChannelReason): AlertChannelInfo => ({ state: 'off', reason });
const UNKNOWN = (reason: AlertChannelReason): AlertChannelInfo => ({ state: 'unknown', reason });

function preferenceState(
    preferences: { event_type: string; enabled: boolean }[] | undefined,
    event: RuleEvent,
): AlertChannelInfo {
    if (!Array.isArray(preferences)) return UNKNOWN('unknown');
    const matches = preferences.filter(pref => pref?.event_type === event);
    // Sin fila no hay opt-in. Con filas ambiguas no confirmar la entrega.
    if (!matches.length) return OFF('disabled');
    if (matches.length !== 1 || typeof matches[0].enabled !== 'boolean') return UNKNOWN('unknown');
    return matches[0].enabled ? { state: 'on', reason: 'on' } : OFF('disabled');
}

export function summarizeAlertChannels(
    telegramStatus: TelegramStatus | null,
    delivery: DeliveryChannelsData | null,
    alertType: ChannelRule['type'],
): AlertChannelSummary {
    return summarizeEventChannels(telegramStatus, delivery, ruleEvent({ type: alertType }));
}

function summarizeEventChannels(
    telegramStatus: TelegramStatus | null,
    delivery: DeliveryChannelsData | null,
    event: RuleEvent | null,
): AlertChannelSummary {
    const inApp: AlertChannelInfo = { state: 'on', reason: 'on' };
    const typeOnlyApp = event === null;

    const bot = personalTelegramBotAvailable(telegramStatus);
    // Las lecturas de overview y canales pueden solaparse con un cambio de
    // configuración. Si discrepan o una falló, no prometemos la entrega.
    const fromPanel = delivery?.telegramConfigured;
    const telegramAvailable = fromPanel === undefined || fromPanel === bot ? bot : null;
    let telegram: AlertChannelInfo;
    if (telegramAvailable === null) {
        // Sin dato no se afirma nada: el alta no promete un Telegram que no
        // se ha comprobado.
        telegram = UNKNOWN('unknown');
    } else if (!telegramAvailable) {
        telegram = OFF('server');
    } else if (typeOnlyApp) {
        telegram = OFF('typeOnlyApp');
    } else if (!Array.isArray(delivery?.telegramSubs)) {
        // La lectura de suscripciones falló en el servidor: sin dato no se
        // afirma ni vinculado ni sin vincular.
        telegram = UNKNOWN('unknown');
    } else {
        const subs: TelegramSubscription[] = delivery.telegramSubs;
        if (!privateTelegramChatId(subs)) {
            telegram = OFF('unlinked');
        } else {
            telegram = preferenceState(subs, event);
        }
    }

    let email: AlertChannelInfo;
    const emailStatus: EmailAlertStatus | null | undefined = delivery?.emailStatus;
    if (typeOnlyApp) {
        email = OFF('typeOnlyApp');
    } else if (typeof emailStatus?.smtp !== 'boolean') {
        email = UNKNOWN('unknown');
    } else if (!emailStatus.smtp) {
        email = OFF('server');
    } else if (emailStatus.email === null) {
        email = OFF('unbound');
    } else if (typeof emailStatus.email !== 'string' || !emailStatus.email.trim()) {
        email = UNKNOWN('unknown');
    } else {
        email = preferenceState(emailStatus.preferences, event);
        if (email.state === 'on') email.email = emailStatus.email;
    }

    let push: AlertChannelInfo;
    const pushStatus: PushStatus | null | undefined = delivery?.pushStatus;
    if (typeOnlyApp) {
        push = OFF('typeOnlyApp');
    } else if (typeof pushStatus?.enabled !== 'boolean') {
        push = UNKNOWN('unknown');
    } else if (!pushStatus.enabled) {
        push = OFF('server');
    } else if (!Number.isSafeInteger(pushStatus.devices) || pushStatus.devices < 0) {
        push = UNKNOWN('unknown');
    } else if (pushStatus.devices === 0) {
        push = OFF('devices');
    } else {
        push = preferenceState(pushStatus.preferences, event);
        if (push.state === 'on') push.devices = pushStatus.devices;
    }

    return {
        inApp,
        telegram,
        email,
        push,
        hasActiveOutbound:
            telegram.state === 'on' || email.state === 'on' || push.state === 'on',
        allKnown:
            telegram.state !== 'unknown' &&
            email.state !== 'unknown' &&
            push.state !== 'unknown',
        typeOnlyApp,
        allServerOff:
            !typeOnlyApp && deliveryChannelsAllServerOff(telegramAvailable, delivery),
    };
}

/** Motivos accionables por canal inactivo, en una sola lista para el
 *  aviso único junto a la bandeja: vincular Telegram, registrar el
 *  dispositivo push o encender el tipo. Un canal apagado en el servidor
 *  no aparece: el usuario no puede hacer nada y anunciarlo era ruido. */
export type InactiveChannelStep = {
    labelKey:
        | 'alerts.deliveryChannels.telegramConnectLink'
        | 'alerts.push.enable'
        | 'alerts.form.channelStepEnable';
    /** Destino YA existente: vinculación y panel de canales, ambos en
     *  Ajustes > Conexiones. Nunca una credencial nueva ni una ruta
     *  inventada. */
    href: '/settings/conexiones' | '/settings/conexiones#canales-entrega';
};

export type InactiveChannelReason = {
    channel: 'telegram' | 'email' | 'push';
    reason: AlertChannelReason;
    /** Clave i18n del motivo exacto (mismas claves que el formulario). */
    labelKey: InactiveChannelLabelKey;
    /** Paso de vinculación/activación que el usuario SÍ puede hacer. */
    step: InactiveChannelStep | null;
};

export type InactiveChannelLabelKey =
    | 'alerts.form.channelTelegramUnlinked'
    | 'alerts.form.channelTelegramDisabled'
    | 'alerts.form.channelEmailDisabled'
    | 'alerts.form.channelPushNoDevices'
    | 'alerts.form.channelPushDisabled';

const REASON_KEYS: Record<InactiveChannelReason['channel'], Partial<Record<AlertChannelReason, InactiveChannelLabelKey>>> = {
    telegram: {
        unlinked: 'alerts.form.channelTelegramUnlinked',
        disabled: 'alerts.form.channelTelegramDisabled',
    },
    email: {
        disabled: 'alerts.form.channelEmailDisabled',
    },
    push: {
        devices: 'alerts.form.channelPushNoDevices',
        disabled: 'alerts.form.channelPushDisabled',
    },
};

const ENABLE_IN_PANEL: InactiveChannelStep = {
    labelKey: 'alerts.form.channelStepEnable',
    href: '/settings/conexiones#canales-entrega',
};

function channelStep(
    channel: InactiveChannelReason['channel'],
    reason: AlertChannelReason,
): InactiveChannelStep | null {
    if (channel === 'telegram' && reason === 'unlinked') {
        return { labelKey: 'alerts.deliveryChannels.telegramConnectLink', href: '/settings/conexiones' };
    }
    if (channel === 'push' && reason === 'devices') {
        return { labelKey: 'alerts.push.enable', href: '/settings/conexiones#canales-entrega' };
    }
    // Vinculado/registrado pero con el tipo desactivado: el interruptor
    // ya existe en el panel de canales de Ajustes > Conexiones.
    if (reason === 'disabled') return ENABLE_IN_PANEL;
    return null;
}

export function inactiveChannelReasons(summary: AlertChannelSummary): InactiveChannelReason[] {
    if (summary.typeOnlyApp) return [];
    const channels = [
        ['telegram', summary.telegram],
        ['email', summary.email],
        ['push', summary.push],
    ] as const;
    // Solo motivos que el usuario puede resolver (vincular, registrar el
    // dispositivo, encender el tipo). Un canal apagado en el servidor no
    // se anuncia: no hay acción posible y el texto era ruido en Inicio,
    // la lista y el formulario.
    return channels
        .filter(([, info]) => info.state !== 'on')
        .flatMap(([channel, info]) => {
            const labelKey = REASON_KEYS[channel][info.reason];
            return labelKey ? [{ channel, reason: info.reason, labelKey, step: channelStep(channel, info.reason) }] : [];
        });
}

/**
 * Qué falta EN EL SERVIDOR para que un canal externo pueda entregar,
 * solo para el panel de Ajustes > Conexiones (el único sitio con
 * controles de canal). Fuera de Ajustes esto sigue sin anunciarse:
 * en Inicio, la bandeja y el formulario era ruido sin acción posible.
 *
 * Solo un false EXPLÍCITO cuenta como «falta configuración»: un dato
 * ausente o una lectura fallida es «sin comprobar» y no se afirma que
 * falte nada. Nunca incluye valores: solo qué pieza falta, para que
 * quien administra la instancia sepa qué guardar en el servidor.
 * - Telegram: bot operativo (TELEGRAM_ENABLED + token del bot).
 * - Correo: SMTP con servidor y remitente (smtp_host_configured).
 * - Push: WEB_PUSH_ENABLED + par VAPID y subject (web_push.is_configured,
 *   que el backend resume en enabled + public_key).
 */
export type InstanceSetupStep = {
    channel: 'telegram' | 'email' | 'push';
    missingKey:
        | 'alerts.deliveryChannels.setupTelegramMissing'
        | 'alerts.deliveryChannels.setupEmailMissing'
        | 'alerts.deliveryChannels.setupPushMissing';
};

export function instanceSetupSteps(
    telegramConfigured: boolean | null | undefined,
    delivery: DeliveryChannelsData | null,
): InstanceSetupStep[] {
    const steps: InstanceSetupStep[] = [];
    if (telegramConfigured === false) {
        steps.push({ channel: 'telegram', missingKey: 'alerts.deliveryChannels.setupTelegramMissing' });
    }
    if (delivery?.emailStatus?.smtp === false) {
        steps.push({ channel: 'email', missingKey: 'alerts.deliveryChannels.setupEmailMissing' });
    }
    const push = delivery?.pushStatus;
    if (push?.enabled === false || (push?.enabled === true && !push.public_key)) {
        steps.push({ channel: 'push', missingKey: 'alerts.deliveryChannels.setupPushMissing' });
    }
    return steps;
}
