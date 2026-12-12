import { createHmac, timingSafeEqual } from 'node:crypto';

import type { SubscriptionState, SubscriptionStatus } from './entitlements';
import { isPaidPlan, type BillingInterval } from './plans';

/**
 * Cliente mínimo de Stripe sin SDK: la API es form-encoded y solo
 * necesitamos Checkout, Billing Portal y verificar webhooks. Sin
 * dependencia nueva que auditar ni lockfile que regenerar; si el
 * volumen crece, el SDK oficial sustituye este fichero sin tocar rutas.
 * Ninguna función se ejecuta con el cobro apagado: las rutas comprueban
 * billingConfig().enabled antes de llamar.
 */
const STRIPE_API = 'https://api.stripe.com/v1';

type FormNode = string | number | boolean | Form | Form[];
interface Form {
    [key: string]: FormNode;
}

function encodeForm(form: Form, prefix = ''): string[] {
    const parts: string[] = [];
    for (const [key, value] of Object.entries(form)) {
        const name = prefix ? `${prefix}[${key}]` : key;
        if (Array.isArray(value)) {
            value.forEach((item, index) => {
                parts.push(...encodeForm(item, `${name}[${index}]`));
            });
        } else if (typeof value === 'object') {
            parts.push(...encodeForm(value, name));
        } else {
            parts.push(`${encodeURIComponent(name)}=${encodeURIComponent(String(value))}`);
        }
    }
    return parts;
}

export class StripeApiError extends Error {
    status: number;
    constructor(status: number, message: string) {
        super(message);
        this.status = status;
    }
}

async function stripePost(
    secretKey: string,
    path: string,
    form: Form,
    idempotencyKey: string,
    fetchImpl: typeof fetch = fetch,
): Promise<Record<string, unknown>> {
    const response = await fetchImpl(`${STRIPE_API}${path}`, {
        method: 'POST',
        headers: {
            Authorization: `Bearer ${secretKey}`,
            'Content-Type': 'application/x-www-form-urlencoded',
            'Idempotency-Key': idempotencyKey,
        },
        body: encodeForm(form).join('&'),
    });
    const data = (await response.json().catch(() => ({}))) as Record<string, unknown>;
    if (!response.ok) {
        const error = data.error as { message?: string } | undefined;
        // Sin volcar la respuesta entera: puede llevar datos del cliente.
        throw new StripeApiError(response.status, error?.message ?? 'Stripe error');
    }
    return data;
}

export interface CheckoutInput {
    userId: string;
    email: string | null;
    plan: 'inversor' | 'pro';
    interval: BillingInterval;
    priceId: string;
    successUrl: string;
    cancelUrl: string;
    existingCustomerId: string | null;
}

export async function createCheckoutSession(
    secretKey: string,
    input: CheckoutInput,
    fetchImpl: typeof fetch = fetch,
): Promise<{ id: string; url: string }> {
    const form: Form = {
        mode: 'subscription',
        client_reference_id: input.userId,
        success_url: input.successUrl,
        cancel_url: input.cancelUrl,
        allow_promotion_codes: true,
        // IVA: Stripe Tax calcula y desglosa; el precio publicado es + IVA.
        automatic_tax: { enabled: true },
        line_items: [{ price: input.priceId, quantity: 1 }],
        metadata: { user_id: input.userId, plan: input.plan, interval: input.interval },
        subscription_data: {
            metadata: { user_id: input.userId, plan: input.plan, interval: input.interval },
        },
    };
    if (input.existingCustomerId) {
        form.customer = input.existingCustomerId;
    } else if (input.email) {
        form.customer_email = input.email;
    }
    const data = await stripePost(
        secretKey,
        '/checkout/sessions',
        form,
        `checkout-${input.userId}-${input.plan}-${input.interval}`,
        fetchImpl,
    );
    return { id: String(data.id), url: String(data.url) };
}

export async function createPortalSession(
    secretKey: string,
    customerId: string,
    returnUrl: string,
    fetchImpl: typeof fetch = fetch,
): Promise<{ url: string }> {
    const data = await stripePost(
        secretKey,
        '/billing_portal/sessions',
        { customer: customerId, return_url: returnUrl },
        `portal-${customerId}-${Date.now()}`,
        fetchImpl,
    );
    return { url: String(data.url) };
}

/**
 * Verificación de firma de webhook (esquema t=…,v1=… de Stripe):
 * HMAC-SHA256 de `${t}.${payload}` con el secreto del endpoint,
 * comparación en tiempo constante y tolerancia de 5 minutos.
 */
export function verifyWebhookSignature(
    payload: string,
    signatureHeader: string | null,
    webhookSecret: string,
    nowMs: number = Date.now(),
    toleranceMs: number = 5 * 60 * 1000,
): boolean {
    if (!signatureHeader) return false;
    let timestamp: number | null = null;
    const signatures: string[] = [];
    for (const part of signatureHeader.split(',')) {
        const [key, value] = part.split('=', 2);
        if (key?.trim() === 't') timestamp = Number(value);
        if (key?.trim() === 'v1' && value) signatures.push(value.trim());
    }
    if (timestamp === null || !Number.isFinite(timestamp) || signatures.length === 0) return false;
    if (Math.abs(nowMs - timestamp * 1000) > toleranceMs) return false;

    const expected = createHmac('sha256', webhookSecret)
        .update(`${timestamp}.${payload}`, 'utf8')
        .digest('hex');
    const expectedBuf = Buffer.from(expected, 'utf8');
    return signatures.some((signature) => {
        const candidate = Buffer.from(signature, 'utf8');
        return candidate.length === expectedBuf.length && timingSafeEqual(candidate, expectedBuf);
    });
}

export interface StripeEvent {
    id: string;
    type: string;
    created: number;
    data: { object: Record<string, unknown> };
}

export interface SubscriptionUpdate extends SubscriptionState {
    userId: string | null;
    stripeCustomerId: string | null;
    stripeSubscriptionId: string | null;
    eventId: string;
    eventCreated: number;
}

const KNOWN_STATUSES: SubscriptionStatus[] = [
    'active', 'trialing', 'past_due', 'canceled', 'unpaid',
    'incomplete', 'incomplete_expired', 'paused',
];

function asRecord(value: unknown): Record<string, unknown> {
    return value && typeof value === 'object' ? (value as Record<string, unknown>) : {};
}

function asString(value: unknown): string | null {
    return typeof value === 'string' && value.length > 0 ? value : null;
}

/**
 * Traduce un evento de Stripe a actualización de suscripción, o null si
 * el evento no toca entitlements. El plan sale de metadata (puesto al
 * crear el checkout), nunca del importe: un precio cambiado en Stripe
 * no debe reasignar planes en silencio.
 */
export function subscriptionUpdateFromEvent(event: StripeEvent): SubscriptionUpdate | null {
    const object = event.data.object;
    const metadata = asRecord(object.metadata);

    if (event.type === 'checkout.session.completed') {
        const plan = asString(metadata.plan);
        if (!plan || !isPaidPlan(plan)) return null;
        return {
            userId: asString(object.client_reference_id) ?? asString(metadata.user_id),
            stripeCustomerId: asString(object.customer),
            stripeSubscriptionId: asString(object.subscription),
            plan,
            // El estado real llega con customer.subscription.*; hasta
            // entonces no se concede acceso solo por completar checkout.
            status: 'incomplete',
            currentPeriodEndMs: null,
            cancelAtPeriodEnd: false,
            eventId: event.id,
            eventCreated: event.created,
        };
    }

    if (
        event.type === 'customer.subscription.created'
        || event.type === 'customer.subscription.updated'
        || event.type === 'customer.subscription.deleted'
    ) {
        const plan = asString(metadata.plan);
        if (!plan || !isPaidPlan(plan)) return null;
        const rawStatus = asString(object.status);
        const status: SubscriptionStatus = event.type === 'customer.subscription.deleted'
            ? 'canceled'
            : (KNOWN_STATUSES.includes(rawStatus as SubscriptionStatus)
                ? (rawStatus as SubscriptionStatus)
                : 'incomplete');
        const periodEnd = typeof object.current_period_end === 'number'
            ? object.current_period_end * 1000
            : null;
        return {
            userId: asString(metadata.user_id),
            stripeCustomerId: asString(object.customer),
            stripeSubscriptionId: asString(object.id),
            plan,
            status,
            currentPeriodEndMs: periodEnd,
            cancelAtPeriodEnd: object.cancel_at_period_end === true,
            eventId: event.id,
            eventCreated: event.created,
        };
    }

    return null;
}
