import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { billingConfig } from '@/lib/billing/config';
import { getSubscription } from '@/lib/billing/store';
import { createPortalSession, StripeApiError } from '@/lib/billing/stripe';

/**
 * Portal de cliente de Stripe: cambiar tarjeta, ver facturas y
 * cancelar sin pasar por soporte. Solo para quien ya es cliente;
 * con el cobro apagado responde 404 como el resto de billing.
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
    const subscription = await getSubscription(user.id);
    if (!subscription.stripeCustomerId) {
        return Response.json(
            { error: 'no_customer' },
            { status: 409, headers: { 'Cache-Control': 'no-store' } },
        );
    }
    const origin = new URL(request.url).origin;
    try {
        const session = await createPortalSession(
            config.secretKey,
            subscription.stripeCustomerId,
            `${origin}/settings`,
        );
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
