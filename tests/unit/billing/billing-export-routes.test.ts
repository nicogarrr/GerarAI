import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    billingConfig: vi.fn(),
    requireAuthenticatedUser: vi.fn(),
    getSubscription: vi.fn(),
    applySubscriptionUpdate: vi.fn(),
    createCheckoutSession: vi.fn(),
    createPortalSession: vi.fn(),
    verifyWebhookSignature: vi.fn(),
    subscriptionUpdateFromEvent: vi.fn(),
    proxyZipDownload: vi.fn(),
}));

vi.mock('@/lib/billing/config', () => ({ billingConfig: mocks.billingConfig }));
vi.mock('@/lib/auth/require-user', () => ({
    requireAuthenticatedUser: mocks.requireAuthenticatedUser,
}));
vi.mock('@/lib/billing/store', () => ({
    getSubscription: mocks.getSubscription,
    applySubscriptionUpdate: mocks.applySubscriptionUpdate,
}));
vi.mock('@/lib/billing/stripe', () => {
    class StripeApiError extends Error {}
    return {
        StripeApiError,
        createCheckoutSession: mocks.createCheckoutSession,
        createPortalSession: mocks.createPortalSession,
        verifyWebhookSignature: mocks.verifyWebhookSignature,
        subscriptionUpdateFromEvent: mocks.subscriptionUpdateFromEvent,
    };
});
vi.mock('@/lib/research/zip-proxy', () => ({ proxyZipDownload: mocks.proxyZipDownload }));

import { POST as checkout } from '@/app/api/billing/checkout/route';
import { POST as portal } from '@/app/api/billing/portal/route';
import { GET as status } from '@/app/api/billing/status/route';
import { POST as webhook } from '@/app/api/billing/webhook/route';
import { GET as exportYear } from '@/app/api/export/[year]/route';
import { StripeApiError } from '@/lib/billing/stripe';
import { AuthenticationError } from '@/lib/types/errors';

const ENABLED = {
    enabled: true,
    missing: [],
    secretKey: 'sk_test_fake',
    webhookSecret: 'whsec_fake',
    priceIds: {
        inversor: { monthly: 'price_inv_m', annual: 'price_inv_a' },
        pro: { monthly: 'price_pro_m', annual: 'price_pro_a' },
    },
};
const DISABLED = {
    enabled: false,
    missing: ['BILLING_ENABLED=1'],
    secretKey: null,
    webhookSecret: null,
    priceIds: {
        inversor: { monthly: null, annual: null },
        pro: { monthly: null, annual: null },
    },
};
const FREE_SUB = {
    plan: 'free',
    status: null,
    currentPeriodEndMs: null,
    cancelAtPeriodEnd: false,
    stripeCustomerId: null,
    stripeSubscriptionId: null,
};

function post(url: string, body?: unknown, headers: Record<string, string> = {}) {
    return new Request(url, {
        method: 'POST',
        headers: { 'content-type': 'application/json', ...headers },
        body: typeof body === 'string' ? body : JSON.stringify(body ?? {}),
    });
}

beforeEach(() => {
    vi.clearAllMocks();
    mocks.billingConfig.mockReturnValue(ENABLED);
    mocks.requireAuthenticatedUser.mockResolvedValue({ id: 'user_1', email: 'a@example.com' });
    mocks.getSubscription.mockResolvedValue(FREE_SUB);
});

describe('POST /api/billing/checkout', () => {
    it('cobro apagado: 404 sin pedir sesión ni tocar Stripe', async () => {
        mocks.billingConfig.mockReturnValue(DISABLED);
        const res = await checkout(post('https://app.example/api/billing/checkout', { plan: 'pro', interval: 'monthly' }));
        expect(res.status).toBe(404);
        expect(await res.json()).toEqual({ error: 'billing_not_enabled' });
        expect(res.headers.get('cache-control')).toBe('no-store');
        expect(mocks.requireAuthenticatedUser).not.toHaveBeenCalled();
        expect(mocks.createCheckoutSession).not.toHaveBeenCalled();
    });

    it('plan o intervalo fuera de la lista cerrada: 400', async () => {
        for (const body of [{ plan: 'enterprise', interval: 'monthly' }, { plan: 'pro', interval: 'weekly' }, {}]) {
            const res = await checkout(post('https://app.example/api/billing/checkout', body));
            expect(res.status).toBe(400);
            expect(await res.json()).toEqual({ error: 'invalid_plan' });
        }
        expect(mocks.createCheckoutSession).not.toHaveBeenCalled();
    });

    it('precio no configurado para el plan: 404', async () => {
        mocks.billingConfig.mockReturnValue({
            ...ENABLED,
            priceIds: { ...ENABLED.priceIds, pro: { monthly: null, annual: 'price_pro_a' } },
        });
        const res = await checkout(post('https://app.example/api/billing/checkout', { plan: 'pro', interval: 'monthly' }));
        expect(res.status).toBe(404);
    });

    it('crea la sesión con el Price ID configurado, nunca con uno del cliente', async () => {
        mocks.getSubscription.mockResolvedValue({ ...FREE_SUB, stripeCustomerId: 'cus_1' });
        mocks.createCheckoutSession.mockResolvedValue({ url: 'https://checkout.stripe.example/s' });
        const res = await checkout(post('https://app.example/api/billing/checkout', {
            plan: 'inversor', interval: 'annual', priceId: 'price_gratis', amount: 0,
        }));
        expect(res.status).toBe(200);
        expect(await res.json()).toEqual({ url: 'https://checkout.stripe.example/s' });
        expect(mocks.createCheckoutSession).toHaveBeenCalledWith('sk_test_fake', expect.objectContaining({
            userId: 'user_1',
            plan: 'inversor',
            interval: 'annual',
            priceId: 'price_inv_a',
            existingCustomerId: 'cus_1',
            successUrl: 'https://app.example/settings?billing=ok',
            cancelUrl: 'https://app.example/precios?billing=cancelado',
        }));
    });

    it('error de Stripe: 502 sin filtrar detalle; otro error se propaga', async () => {
        mocks.createCheckoutSession.mockRejectedValue(new StripeApiError(502, 'detalle interno'));
        const res = await checkout(post('https://app.example/api/billing/checkout', { plan: 'pro', interval: 'monthly' }));
        expect(res.status).toBe(502);
        expect(await res.json()).toEqual({ error: 'stripe_error' });
        mocks.createCheckoutSession.mockRejectedValue(new Error('boom'));
        await expect(checkout(post('https://app.example/api/billing/checkout', { plan: 'pro', interval: 'monthly' })))
            .rejects.toThrow('boom');
    });

    it('sin sesión: 401 del contrato común', async () => {
        mocks.requireAuthenticatedUser.mockRejectedValue(new AuthenticationError('No autenticado'));
        const res = await checkout(post('https://app.example/api/billing/checkout', { plan: 'pro', interval: 'monthly' }));
        expect(res.status).toBe(401);
    });
});

describe('POST /api/billing/portal', () => {
    it('apagado 404; sin cliente Stripe 409; con cliente devuelve la URL', async () => {
        mocks.billingConfig.mockReturnValue(DISABLED);
        expect((await portal(post('https://app.example/api/billing/portal'))).status).toBe(404);

        mocks.billingConfig.mockReturnValue(ENABLED);
        const sinCliente = await portal(post('https://app.example/api/billing/portal'));
        expect(sinCliente.status).toBe(409);
        expect(await sinCliente.json()).toEqual({ error: 'no_customer' });

        mocks.getSubscription.mockResolvedValue({ ...FREE_SUB, stripeCustomerId: 'cus_9' });
        mocks.createPortalSession.mockResolvedValue({ url: 'https://billing.stripe.example/p' });
        const res = await portal(post('https://app.example/api/billing/portal'));
        expect(res.status).toBe(200);
        expect(await res.json()).toEqual({ url: 'https://billing.stripe.example/p' });
        expect(mocks.createPortalSession).toHaveBeenCalledWith(
            'sk_test_fake', 'cus_9', 'https://app.example/settings',
        );
    });
});

describe('GET /api/billing/status', () => {
    it('apagado: free sin tocar la BD ni filtrar secretos', async () => {
        mocks.billingConfig.mockReturnValue(DISABLED);
        const res = await status();
        const body = await res.json();
        expect(body.enabled).toBe(false);
        expect(body.plan).toBe('free');
        expect(body.status).toBeNull();
        // Beta sin cobro: ni precios ni límites de planes previstos.
        expect(body.pricesEur).toBeNull();
        expect(body.limits).toBeNull();
        expect(JSON.stringify(body)).not.toMatch(/sk_|whsec_|price_|9\.99|19\.99/);
        expect(mocks.getSubscription).not.toHaveBeenCalled();
    });

    it('encendido: plan efectivo de la suscripción activa', async () => {
        mocks.getSubscription.mockResolvedValue({
            plan: 'pro',
            status: 'active',
            currentPeriodEndMs: Date.now() + 86_400_000,
            cancelAtPeriodEnd: true,
            stripeCustomerId: 'cus_1',
            stripeSubscriptionId: 'sub_1',
        });
        const body = await (await status()).json();
        expect(body.enabled).toBe(true);
        expect(body.plan).toBe('pro');
        expect(body.cancelAtPeriodEnd).toBe(true);
        expect(body.currentPeriodEnd).toMatch(/^\d{4}-\d{2}-\d{2}T/);
        expect(JSON.stringify(body)).not.toContain('cus_1');
    });
});

describe('POST /api/billing/webhook', () => {
    it('apagado: 503 para que Stripe reintente, sin aplicar nada', async () => {
        mocks.billingConfig.mockReturnValue(DISABLED);
        const res = await webhook(post('https://app.example/api/billing/webhook', '{"id":"evt_1"}'));
        expect(res.status).toBe(503);
        expect(mocks.applySubscriptionUpdate).not.toHaveBeenCalled();
    });

    it('firma inválida: 400 sin aplicar; JSON inválido con firma válida: 400', async () => {
        mocks.verifyWebhookSignature.mockReturnValue(false);
        const res = await webhook(post('https://app.example/api/billing/webhook', '{"id":"evt_1"}', { 'stripe-signature': 'mala' }));
        expect(res.status).toBe(400);
        expect(await res.json()).toEqual({ error: 'invalid_signature' });

        mocks.verifyWebhookSignature.mockReturnValue(true);
        const res2 = await webhook(post('https://app.example/api/billing/webhook', 'no-json', { 'stripe-signature': 'ok' }));
        expect(res2.status).toBe(400);
        expect(await res2.json()).toEqual({ error: 'invalid_json' });
        expect(mocks.applySubscriptionUpdate).not.toHaveBeenCalled();
    });

    it('evento con actualización la aplica; evento ajeno se acepta sin aplicar', async () => {
        mocks.verifyWebhookSignature.mockReturnValue(true);
        const update = { userId: 'user_1', plan: 'pro', status: 'active' };
        mocks.subscriptionUpdateFromEvent.mockReturnValue(update);
        const res = await webhook(post('https://app.example/api/billing/webhook', '{"id":"evt_1","type":"customer.subscription.updated"}', { 'stripe-signature': 'ok' }));
        expect(res.status).toBe(200);
        expect(await res.json()).toEqual({ received: true });
        expect(mocks.applySubscriptionUpdate).toHaveBeenCalledWith(update);
        // La firma se verifica sobre el cuerpo crudo exacto.
        expect(mocks.verifyWebhookSignature).toHaveBeenCalledWith(
            '{"id":"evt_1","type":"customer.subscription.updated"}', 'ok', 'whsec_fake',
        );

        mocks.subscriptionUpdateFromEvent.mockReturnValue(null);
        const res2 = await webhook(post('https://app.example/api/billing/webhook', '{"id":"evt_2","type":"invoice.paid"}', { 'stripe-signature': 'ok' }));
        expect(res2.status).toBe(200);
        expect(mocks.applySubscriptionUpdate).toHaveBeenCalledTimes(1);
    });
});

describe('GET /api/export/[year]', () => {
    const ctx = (year: string) => ({ params: Promise.resolve({ year }) });

    it('año o formato fuera de la lista blanca: 400 sin proxy', async () => {
        for (const [year, qs] of [['20a6', 'format=xlsx'], ['1999', 'format=xlsx'], ['2101', 'format=zip'], ['2026', 'format=csv'], ['2026', '']]) {
            const res = await exportYear(new Request(`https://app.example/api/export/${year}?${qs}`), ctx(year));
            expect(res.status).toBe(400);
        }
        expect(mocks.proxyZipDownload).not.toHaveBeenCalled();
    });

    it('xlsx y zip delegan en el proxy con ruta construida de literales validados', async () => {
        mocks.proxyZipDownload.mockResolvedValue(new Response('binario', { status: 200 }));
        const res = await exportYear(new Request('https://app.example/api/export/2026?format=xlsx'), ctx('2026'));
        expect(res.status).toBe(200);
        expect(mocks.proxyZipDownload).toHaveBeenCalledWith(expect.objectContaining({
            path: '/api/export/2026?format=xlsx',
            filename: 'gerarai-export-2026.xlsx',
            contentType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            maxBytes: 25 * 1024 * 1024,
        }));
        await exportYear(new Request('https://app.example/api/export/2025?format=zip'), ctx('2025'));
        expect(mocks.proxyZipDownload).toHaveBeenLastCalledWith(expect.objectContaining({
            path: '/api/export/2025?format=zip',
            filename: 'gerarai-export-2025.zip',
            contentType: 'application/zip',
        }));
    });

    it('sin sesión: 401 y no se delega', async () => {
        mocks.requireAuthenticatedUser.mockRejectedValue(new AuthenticationError('No autenticado'));
        const res = await exportYear(new Request('https://app.example/api/export/2026?format=zip'), ctx('2026'));
        expect(res.status).toBe(401);
        expect(mocks.proxyZipDownload).not.toHaveBeenCalled();
    });
});
