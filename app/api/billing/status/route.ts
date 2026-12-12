import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { billingConfig } from '@/lib/billing/config';
import { resolveEffectivePlan } from '@/lib/billing/entitlements';
import { PLAN_LIMITS, PLAN_PRICES_EUR } from '@/lib/billing/plans';
import { getSubscription } from '@/lib/billing/store';

/**
 * Estado de plan para la app: misma fuente que la landing (precios y
 * límites de lib/billing/plans). Sin secretos ni ids de Stripe.
 * Con el cobro apagado dice enabled:false y plan free, sin tocar BD:
 * la beta no debe depender de una colección que aún no existe.
 */
async function getHandler() {
    const user = await requireAuthenticatedUser();
    const config = billingConfig();
    if (!config.enabled) {
        return Response.json(
            {
                enabled: false,
                plan: 'free',
                status: null,
                cancelAtPeriodEnd: false,
                currentPeriodEnd: null,
                limits: PLAN_LIMITS.free,
                pricesEur: PLAN_PRICES_EUR,
                vatIncluded: false,
            },
            { headers: { 'Cache-Control': 'no-store' } },
        );
    }
    const subscription = await getSubscription(user.id);
    const plan = resolveEffectivePlan(subscription, Date.now());
    return Response.json(
        {
            enabled: true,
            plan,
            status: subscription.status,
            cancelAtPeriodEnd: subscription.cancelAtPeriodEnd,
            currentPeriodEnd: subscription.currentPeriodEndMs
                ? new Date(subscription.currentPeriodEndMs).toISOString()
                : null,
            limits: PLAN_LIMITS[plan],
            pricesEur: PLAN_PRICES_EUR,
            vatIncluded: false,
        },
        { headers: { 'Cache-Control': 'no-store' } },
    );
}

export const GET = withAuthErrors(getHandler);
