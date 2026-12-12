import { STRIPE_PRICE_ENV, type BillingInterval } from './plans';

/**
 * Puerta del cobro. Apagada por defecto y con doble llave: sin
 * BILLING_ENABLED=1 exacto no hay checkout ni portal aunque existan
 * claves, y con el flag pero sin cuenta/precios/webhook tampoco.
 * Activar exige además, fuera del código: cuenta Stripe del titular,
 * dictamen legal (MiFID/RGPD) y licencia de datos comercial.
 * Nunca se devuelve ningún secreto: solo nombres de variables ausentes.
 */
export interface BillingConfig {
    enabled: boolean;
    /** Nombres de variables que faltan (sin valores). Vacío si enabled. */
    missing: string[];
    secretKey: string | null;
    webhookSecret: string | null;
    priceIds: Record<'inversor' | 'pro', Record<BillingInterval, string | null>>;
}

type Env = Record<string, string | undefined>;

function clean(value: string | undefined): string | null {
    const trimmed = (value ?? '').trim();
    return trimmed.length > 0 ? trimmed : null;
}

export function billingConfig(env: Env = process.env): BillingConfig {
    const missing: string[] = [];
    if ((env.BILLING_ENABLED ?? '').trim() !== '1') missing.push('BILLING_ENABLED=1');

    const secretKey = clean(env.STRIPE_SECRET_KEY);
    if (!secretKey) missing.push('STRIPE_SECRET_KEY');
    const webhookSecret = clean(env.STRIPE_WEBHOOK_SECRET);
    if (!webhookSecret) missing.push('STRIPE_WEBHOOK_SECRET');

    const priceIds = {
        inversor: {
            monthly: clean(env[STRIPE_PRICE_ENV.inversor.monthly]),
            annual: clean(env[STRIPE_PRICE_ENV.inversor.annual]),
        },
        pro: {
            monthly: clean(env[STRIPE_PRICE_ENV.pro.monthly]),
            annual: clean(env[STRIPE_PRICE_ENV.pro.annual]),
        },
    };
    for (const plan of ['inversor', 'pro'] as const) {
        for (const interval of ['monthly', 'annual'] as const) {
            if (!priceIds[plan][interval]) missing.push(STRIPE_PRICE_ENV[plan][interval]);
        }
    }

    return { enabled: missing.length === 0, missing, secretKey, webhookSecret, priceIds };
}
