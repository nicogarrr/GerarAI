import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { billingConfig } from '@/lib/billing/config';
import { isPaidPlan, parseBillingInterval } from '@/lib/billing/plans';
import { getSubscription } from '@/lib/billing/store';
import { createCheckoutSession, StripeApiError } from '@/lib/billing/stripe';

/**
 * Crea una sesión de Stripe Checkout para el usuario autenticado.
 * Con el cobro apagado (defecto) responde 404: la ruta no existe para
 * el usuario, igual que /precios sin su flag. El plan y el intervalo
 * vienen del cliente pero se validan contra la lista cerrada; el
 * precio lo pone el Price ID configurado, nunca el cliente.
 */
async function postHandler(request: Request) {
    const config = billingConfig();
    if (!config.enabled || !config.secretKey) {
        return Response.json(
            { error: 'billing_not_enabled' },
            { status: 404, headers: { 'Cache-Control': 'no-store' } },
        );
    }
    const user = await requireAuthenticatedUser();
    const body = (await request.json().catch(() => ({}))) as Record<string, unknown>;
    const plan = typeof body.plan === 'string' ? body.plan : '';
    const interval = parseBillingInterval(body.interval);
    if (!isPaidPlan(plan) || !interval) {
        return Response.json(
            { error: 'invalid_plan' },
            { status: 400, headers: { 'Cache-Control': 'no-store' } },
        );
    }
    const priceId = config.priceIds[plan][interval];
    if (!priceId) {
        return Response.json(
            { error: 'billing_not_enabled' },
            { status: 404, headers: { 'Cache-Control': 'no-store' } },
        );
    }
    const origin = new URL(request.url).origin;
    const existing = await getSubscription(user.id).catch(() => null);
    try {
        const session = await createCheckoutSession(config.secretKey, {
            userId: user.id,
            email: user.email ?? null,
            plan,
            interval,
            priceId,
            successUrl: `${origin}/settings?billing=ok`,
            cancelUrl: `${origin}/precios?billing=cancelado`,
            existingCustomerId: existing?.stripeCustomerId ?? null,
        });
        return Response.json(
            { url: session.url },
            { headers: { 'Cache-Control': 'no-store' } },
        );
    } catch (error) {
        if (error instanceof StripeApiError) {
            return Response.json(
                { error: 'stripe_error' },
                { status: 502, headers: { 'Cache-Control': 'no-store' } },
            );
        }
        throw error;
    }
}

export const POST = withAuthErrors(postHandler);
