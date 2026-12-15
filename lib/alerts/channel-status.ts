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
 *   /alerts. Es el único canal de una regla.
 * - Telegram es canal de regla: el alta lo añade solo si el servidor está
 *   configurado, y el envío exige además el chat del usuario vinculado y el
 *   consentimiento (opt-in) para el tipo de evento.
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

    let telegram: AlertChannelInfo;
    if (!telegramStatus) {
        // Sin dato no se afirma nada: el alta no promete un Telegram que no
        // se ha comprobado.
        telegram = UNKNOWN('unknown');
    } else if (!telegramStatus.configured) {
        telegram = OFF('server');
    } else if (typeOnlyApp) {
        telegram = OFF('typeOnlyApp');
    } else if (delivery?.telegramSubs == null) {
        // La lectura de suscripciones falló en el servidor: sin dato no se
        // afirma ni vinculado ni sin vincular.
        telegram = UNKNOWN('unknown');
    } else {
        const subs: TelegramSubscription[] = delivery.telegramSubs;
        const linked = subs.find(
            (sub) => typeof sub.chat_id === 'string' && sub.chat_id.length > 0,
        );
        if (!linked) {
            telegram = OFF('unlinked');
        } else if (
            !subs.some((sub) => sub.event_type === 'price_alert' && sub.enabled)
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
            !typeOnlyApp && deliveryChannelsAllServerOff(telegramStatus?.configured, delivery),
    };
}

/** Motivo exacto por canal inactivo, en una sola lista para el aviso
 *  único junto a la bandeja/Inicio: «Telegram sin configurar en el
 *  servidor · Correo no configurado · Push sin dispositivos» en vez de
 *  un genérico «sin canal activo» que obliga a bajar al panel para
 *  saber qué falta en cada canal. Solo canales externos no activos;
 *  un canal activo no se lista (ya se nombra en el resumen positivo). */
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
    /** Paso de vinculación/activación que el usuario SÍ puede hacer, o
     *  null cuando no lo hay: apagado en el servidor (administrador),
     *  correo de sesión desconocido (el motivo ya dice recargar) o
     *  estado sin comprobar. Sin paso no se finge una acción. */
    step: InactiveChannelStep | null;
};

export type InactiveChannelLabelKey =
    | 'alerts.form.channelTelegramServerOff'
    | 'alerts.form.channelTelegramUnlinked'
    | 'alerts.form.channelTelegramDisabled'
    | 'alerts.email.serverOff'
    | 'alerts.email.noBinding'
    | 'alerts.form.channelEmailDisabled'
    | 'alerts.push.serverOff'
    | 'alerts.form.channelPushNoDevices'
    | 'alerts.form.channelPushDisabled'
    | 'alerts.form.channelUnknown';

const REASON_KEYS: Record<InactiveChannelReason['channel'], Partial<Record<AlertChannelReason, InactiveChannelLabelKey>>> = {
    telegram: {
        server: 'alerts.form.channelTelegramServerOff',
        unlinked: 'alerts.form.channelTelegramUnlinked',
        disabled: 'alerts.form.channelTelegramDisabled',
        unknown: 'alerts.form.channelUnknown',
    },
    email: {
        server: 'alerts.email.serverOff',
        unbound: 'alerts.email.noBinding',
        disabled: 'alerts.form.channelEmailDisabled',
        unknown: 'alerts.form.channelUnknown',
    },
    push: {
        server: 'alerts.push.serverOff',
        devices: 'alerts.form.channelPushNoDevices',
        disabled: 'alerts.form.channelPushDisabled',
        unknown: 'alerts.form.channelUnknown',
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
    return channels
        .filter(([, info]) => info.state !== 'on')
        .map(([channel, info]) => ({
            channel,
            reason: info.reason,
            labelKey: REASON_KEYS[channel][info.reason] ?? 'alerts.form.channelUnknown',
            step: channelStep(channel, info.reason),
        }));
}
