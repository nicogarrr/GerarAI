import { createHmac } from 'node:crypto';

import { describe, expect, it } from 'vitest';

import { billingConfig } from '@/lib/billing/config';
import {
    canUse,
    resolveEffectivePlan,
    PAST_DUE_GRACE_MS,
    type SubscriptionState,
} from '@/lib/billing/entitlements';
import { PLAN_LIMITS, PLAN_PRICES_EUR } from '@/lib/billing/plans';
import {
    subscriptionUpdateFromEvent,
    verifyWebhookSignature,
    type StripeEvent,
} from '@/lib/billing/stripe';
import en from '@/lib/i18n/messages/en/landing.json';
import es from '@/lib/i18n/messages/es/landing.json';

const FULL_ENV = {
    BILLING_ENABLED: '1',
    STRIPE_SECRET_KEY: 'sk_test_x',
    STRIPE_WEBHOOK_SECRET: 'whsec_x',
    STRIPE_PRICE_INVERSOR_MONTHLY: 'price_a',
    STRIPE_PRICE_INVERSOR_ANNUAL: 'price_b',
    STRIPE_PRICE_PRO_MONTHLY: 'price_c',
    STRIPE_PRICE_PRO_ANNUAL: 'price_d',
};

describe('billingConfig (cobro apagado por defecto, doble llave)', () => {
    it('sin variables: apagado y dice qué falta sin valores', () => {
        const config = billingConfig({});
        expect(config.enabled).toBe(false);
        expect(config.missing).toContain('BILLING_ENABLED=1');
        expect(config.missing).toContain('STRIPE_SECRET_KEY');
        expect(config.secretKey).toBeNull();
    });

    it('con claves pero sin flag exacto: sigue apagado', () => {
        expect(billingConfig({ ...FULL_ENV, BILLING_ENABLED: 'true' }).enabled).toBe(false);
        expect(billingConfig({ ...FULL_ENV, BILLING_ENABLED: '0' }).enabled).toBe(false);
        const sinFlag: Record<string, string> = { ...FULL_ENV };
        delete sinFlag.BILLING_ENABLED;
        expect(billingConfig(sinFlag).enabled).toBe(false);
    });

    it('con flag pero falta un precio: apagado', () => {
        const incompleto: Record<string, string> = { ...FULL_ENV };
        delete incompleto.STRIPE_PRICE_PRO_ANNUAL;
        const config = billingConfig(incompleto);
        expect(config.enabled).toBe(false);
        expect(config.missing).toEqual(['STRIPE_PRICE_PRO_ANNUAL']);
    });

    it('todo presente: encendido', () => {
        expect(billingConfig(FULL_ENV).enabled).toBe(true);
        expect(billingConfig(FULL_ENV).missing).toEqual([]);
    });
});

describe('planes y límites coherentes con la landing', () => {
    it('precios del informe: Núcleo 9,99/99 y Pro 19,99/199 + IVA', () => {
        expect(PLAN_PRICES_EUR.inversor).toEqual({ monthly: 9.99, annual: 99 });
        expect(PLAN_PRICES_EUR.pro).toEqual({ monthly: 19.99, annual: 199 });
        expect(es.precios.priceNote).toMatch(/IVA/);
    });

    it('la landing promete lo que los límites conceden', () => {
        // Núcleo: tesis viva, cartera reconciliada, fiscal ES, alertas
        // externas y hasta 3 carteras; sin Cerebro.
        expect(PLAN_LIMITS.inversor.portfolios).toBe(3);
        expect(Object.values(es.precios.inversor.features).join(' ')).toMatch(/hasta 3 carteras/);
        expect(PLAN_LIMITS.inversor.livingThesis).toBe(true);
        expect(PLAN_LIMITS.inversor.reconciledPortfolio).toBe(true);
        expect(PLAN_LIMITS.inversor.taxReportEs).toBe(true);
        expect(PLAN_LIMITS.inversor.externalAlerts).toBe(true);
        expect(PLAN_LIMITS.inversor.brain).toBe(false);
        // Pro: Cerebro y exportaciones completas.
        expect(PLAN_LIMITS.pro.brain).toBe(true);
        expect(PLAN_LIMITS.pro.fullExports).toBe(true);
        expect(Object.values(es.precios.pro.features).join(' ')).toMatch(/Cerebro/);
        expect(Object.values(en.precios.pro.features).join(' ')).toMatch(/Brain/);
        // Free no promete ninguna capacidad de pago.
        expect(Object.values(PLAN_LIMITS.free).filter((v) => v === true)).toEqual([]);
    });

    it('los límites crecen con el plan, nunca decrecen', () => {
        expect(PLAN_LIMITS.free.portfolios).toBeLessThan(PLAN_LIMITS.inversor.portfolios);
        expect(PLAN_LIMITS.inversor.portfolios).toBeLessThan(PLAN_LIMITS.pro.portfolios);
    });
});

const NOW = Date.UTC(2027, 0, 15);
const state = (patch: Partial<SubscriptionState>): SubscriptionState => ({
    plan: 'inversor',
    status: 'active',
    currentPeriodEndMs: NOW + 86_400_000,
    cancelAtPeriodEnd: false,
    ...patch,
});

describe('resolveEffectivePlan', () => {
    it('active/trialing conceden el plan pagado', () => {
        expect(resolveEffectivePlan(state({}), NOW)).toBe('inversor');
        expect(resolveEffectivePlan(state({ status: 'trialing' }), NOW)).toBe('inversor');
        expect(canUse(state({ plan: 'pro' }), 'brain', NOW)).toBe(true);
        expect(canUse(state({}), 'brain', NOW)).toBe(false);
    });

    it('past_due mantiene durante la gracia y luego cae a free', () => {
        const pastDue = state({ status: 'past_due', currentPeriodEndMs: NOW });
        expect(resolveEffectivePlan(pastDue, NOW + PAST_DUE_GRACE_MS - 1)).toBe('inversor');
        expect(resolveEffectivePlan(pastDue, NOW + PAST_DUE_GRACE_MS + 1)).toBe('free');
    });

    it('cancelado conserva hasta fin del periodo pagado, no más', () => {
        const canceled = state({ status: 'canceled', currentPeriodEndMs: NOW + 1000 });
        expect(resolveEffectivePlan(canceled, NOW)).toBe('inversor');
        expect(resolveEffectivePlan(canceled, NOW + 2000)).toBe('free');
    });

    it('incomplete o sin suscripción nunca conceden plan', () => {
        expect(resolveEffectivePlan(state({ status: 'incomplete' }), NOW)).toBe('free');
        expect(resolveEffectivePlan(state({ status: null, plan: 'free' }), NOW)).toBe('free');
    });
});

function signed(payload: string, secret: string, timestampSeconds: number): string {
    const signature = createHmac('sha256', secret)
        .update(`${timestampSeconds}.${payload}`, 'utf8')
        .digest('hex');
    return `t=${timestampSeconds},v1=${signature}`;
}

describe('verifyWebhookSignature', () => {
    const payload = '{"id":"evt_1"}';
    const secret = 'whsec_test';
    const ts = Math.floor(NOW / 1000);

    it('acepta firma válida dentro de tolerancia', () => {
        expect(verifyWebhookSignature(payload, signed(payload, secret, ts), secret, NOW)).toBe(true);
    });

    it('rechaza payload alterado, secreto distinto y firma vieja', () => {
        const header = signed(payload, secret, ts);
        expect(verifyWebhookSignature('{"id":"evt_2"}', header, secret, NOW)).toBe(false);
        expect(verifyWebhookSignature(payload, header, 'whsec_otro', NOW)).toBe(false);
        expect(verifyWebhookSignature(payload, signed(payload, secret, ts - 3600), secret, NOW)).toBe(false);
        expect(verifyWebhookSignature(payload, null, secret, NOW)).toBe(false);
        expect(verifyWebhookSignature(payload, 'basura', secret, NOW)).toBe(false);
    });
});

describe('subscriptionUpdateFromEvent', () => {
    const base: StripeEvent = {
        id: 'evt_1',
        type: 'customer.subscription.updated',
        created: 1_800_000_000,
        data: {
            object: {
                id: 'sub_1',
                customer: 'cus_1',
                status: 'active',
                current_period_end: 1_802_592_000,
                cancel_at_period_end: false,
                metadata: { user_id: 'user_1', plan: 'pro' },
            },
        },
    };

    it('subscription.updated activa el plan de metadata', () => {
        const update = subscriptionUpdateFromEvent(base);
        expect(update?.plan).toBe('pro');
        expect(update?.status).toBe('active');
        expect(update?.userId).toBe('user_1');
        expect(update?.currentPeriodEndMs).toBe(1_802_592_000_000);
    });

    it('checkout completado solo no concede acceso (incomplete)', () => {
        const update = subscriptionUpdateFromEvent({
            ...base,
            type: 'checkout.session.completed',
            data: {
                object: {
                    client_reference_id: 'user_1',
                    customer: 'cus_1',
                    subscription: 'sub_1',
                    metadata: { user_id: 'user_1', plan: 'inversor' },
                },
            },
        });
        expect(update?.status).toBe('incomplete');
        expect(update).not.toBeNull();
        expect(resolveEffectivePlan(
            {
                plan: update?.plan ?? 'free',
                status: update?.status ?? null,
                currentPeriodEndMs: null,
                cancelAtPeriodEnd: false,
            },
            NOW,
        )).toBe('free');
    });

    it('deleted cancela; eventos ajenos o sin plan válido se ignoran', () => {
        expect(subscriptionUpdateFromEvent({ ...base, type: 'customer.subscription.deleted' })?.status)
            .toBe('canceled');
        expect(subscriptionUpdateFromEvent({ ...base, type: 'invoice.paid' })).toBeNull();
        expect(subscriptionUpdateFromEvent({
            ...base,
            data: { object: { ...base.data.object, metadata: { user_id: 'u', plan: 'enterprise' } } },
        })).toBeNull();
    });
});
