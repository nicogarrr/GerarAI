import type { EmailAlertStatus } from '@/lib/actions/email-alerts.actions';
import type { PushStatus } from '@/lib/actions/push.actions';
import type { TelegramStatus, TelegramSubscription } from '@/lib/actions/telegram.actions';
import type { DeliveryChannelsData } from '@/lib/alerts/delivery-channels-fetch';
import type { AlertType } from '@/lib/actions/alerts.actions';

/**
 * Estado REAL de cada canal de entrega para una alerta que se está creando,
 * leído de los mismos datos que el panel «Canales de entrega» de /alerts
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
 *   (price_alert) y el servidor puede enviar (SMTP o webhook para el correo;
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

export function rulesChannelScope(
    rules: ReadonlyArray<{ type: AlertType; ruleType?: string }>,
): RulesChannelScope {
    if (rules.length === 0) return 'none';
    const external = rules.some((rule) =>
        rule.ruleType === 'thesis_invalidation'
        || rule.type === 'price_above' || rule.type === 'price_below' || rule.type === 'price_change');
    return external ? 'external' : 'app_only';
}

const OFF = (reason: AlertChannelReason): AlertChannelInfo => ({ state: 'off', reason });
const UNKNOWN = (reason: AlertChannelReason): AlertChannelInfo => ({ state: 'unknown', reason });

function preferenceEnabled(
    preferences: { event_type: string; enabled: boolean }[] | undefined,
    eventType: string,
): boolean {
    // Sin fila no hay opt-in: el backend exige una preferencia activa.
    return preferences?.some((pref) => pref.event_type === eventType && pref.enabled) ?? false;
}

export function summarizeAlertChannels(
    telegramStatus: TelegramStatus | null,
    delivery: DeliveryChannelsData | null,
    alertType: AlertType,
): AlertChannelSummary {
    const inApp: AlertChannelInfo = { state: 'on', reason: 'on' };
    // Solo las alertas de precio tienen tipo de evento externo (price_alert);
    // noticias y resultados solo existen en la app.
    const typeOnlyApp = alertType === 'news' || alertType === 'earnings';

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
        } else if (
            !subs.some((sub) => sub.event_type === 'price_alert' && sub.enabled === true)
        ) {
            telegram = OFF('disabled');
        } else {
            telegram = { state: 'on', reason: 'on' };
        }
    }

    let email: AlertChannelInfo;
    const emailStatus: EmailAlertStatus | null | undefined = delivery?.emailStatus;
    if (typeOnlyApp) {
        email = OFF('typeOnlyApp');
    } else if (!emailStatus) {
        email = UNKNOWN('unknown');
    } else if (!emailStatus.smtp) {
        email = OFF('server');
    } else if (!emailStatus.email) {
        email = OFF('unbound');
    } else if (!preferenceEnabled(emailStatus.preferences, 'price_alert')) {
        email = OFF('disabled');
    } else {
        email = { state: 'on', reason: 'on', email: emailStatus.email };
    }

    let push: AlertChannelInfo;
    const pushStatus: PushStatus | null | undefined = delivery?.pushStatus;
    if (typeOnlyApp) {
        push = OFF('typeOnlyApp');
    } else if (!pushStatus) {
        push = UNKNOWN('unknown');
    } else if (!pushStatus.enabled) {
        push = OFF('server');
    } else if (pushStatus.devices <= 0) {
        push = OFF('devices');
    } else if (!preferenceEnabled(pushStatus.preferences, 'price_alert')) {
        push = OFF('disabled');
    } else {
        push = { state: 'on', reason: 'on', devices: pushStatus.devices };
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
    /** Destino YA existente: vinculación en Ajustes o el panel de esta
     *  página. Nunca una credencial nueva ni una ruta inventada. */
    href: '/settings/conexiones' | '#canales-entrega';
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
    href: '#canales-entrega',
};

function channelStep(
    channel: InactiveChannelReason['channel'],
    reason: AlertChannelReason,
): InactiveChannelStep | null {
    if (channel === 'telegram' && reason === 'unlinked') {
        return { labelKey: 'alerts.deliveryChannels.telegramConnectLink', href: '/settings/conexiones' };
    }
    if (channel === 'push' && reason === 'devices') {
        return { labelKey: 'alerts.push.enable', href: '#canales-entrega' };
    }
    // Vinculado/registrado pero con el tipo desactivado: el interruptor
    // ya existe en el panel de canales de esta misma página.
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
