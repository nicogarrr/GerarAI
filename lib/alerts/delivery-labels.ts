// @ts-expect-error TS5097: node --test (--experimental-strip-types) necesita la extensión.
import { t as esT, type TranslationKey, type TranslationVars } from '../i18n/t.ts';

/** Traductor del idioma elegido; por defecto el español de referencia. */
type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;

/**
 * Etiquetas ES de canal y estado de entrega de una alerta. El valor interno
 * (in_app, delivered...) no se enseña tal cual; uno desconocido se muestra
 * crudo (visible y honesto, nunca inventado). «sin registro» = el motor no
 * guardó entrega para ese canal: no se disfraza de pendiente ni de entregada.
 */
const CANALES: Record<string, TranslationKey> = {
    in_app: 'alerts.deliveryLabels.channel.inApp',
    email: 'alerts.deliveryLabels.channel.email',
    telegram: 'alerts.deliveryLabels.channel.telegram',
    push: 'alerts.deliveryLabels.channel.push',
};

/** Marca interna de «el motor no guardó entrega para este canal». El gate
 *  de i18n prohíbe el literal en componentes: se comparte desde aquí. */
export const SIN_REGISTRO_ENTREGA = 'sin registro';

const ESTADOS_ENTREGA: Record<string, TranslationKey> = {
    delivered: 'alerts.deliveryLabels.status.delivered',
    failed: 'alerts.deliveryLabels.status.failed',
    pending: 'alerts.deliveryLabels.status.pending',
    sending: 'alerts.deliveryLabels.status.sending',
    unknown: 'alerts.deliveryLabels.status.unknown',
    skipped: 'alerts.deliveryLabels.status.skipped',
    not_configured: 'alerts.deliveryLabels.status.notConfigured',
    [SIN_REGISTRO_ENTREGA]: 'alerts.deliveryLabels.status.none',
};

// The dispatcher and historical records may carry free-form provider output.
// Only exact, known reasons are shown, never an unknown message or destination.
const WEBHOOK_ERRORS: Record<string, TranslationKey> = {
    email: 'alerts.deliveryLabels.error.noWebhookEmail',
    push: 'alerts.deliveryLabels.error.noWebhookPush',
};

export function etiquetaErrorEntrega(value: string | null | undefined, ti: TiFn = esT): string | null {
    if (!value?.trim()) return null;
    const channel = /^No webhook configured for (email|push)$/.exec(value)?.[1];
    if (channel) return ti(WEBHOOK_ERRORS[channel]);
    return ti(value === 'dispatch_error' ? 'alerts.deliveryLabels.error.dispatchFailed' : 'alerts.deliveryLabels.error.unknown');
}

export function etiquetaCanal(value: string, ti: TiFn = esT): string {
    const key = Object.hasOwn(CANALES, value) ? CANALES[value] : undefined;
    return key ? ti(key) : value;
}

export function etiquetaEstadoEntrega(value: string, ti: TiFn = esT): string {
    const key = Object.hasOwn(ESTADOS_ENTREGA, value) ? ESTADOS_ENTREGA[value] : undefined;
    return key ? ti(key) : value;
}
